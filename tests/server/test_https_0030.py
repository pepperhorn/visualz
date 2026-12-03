"""Optional TLS must never take the HTTP control server down."""

import asyncio
import json
import os
from pathlib import Path
import socket
import shlex
import ssl
import subprocess
import sys
import time
from urllib.request import urlopen

import aiohttp
import pytest

from visualz.server import Server
from visualz.state import Store


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for(predicate):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    pytest.fail('TLS status did not settle')


@pytest.fixture
def certificate(tmp_path):
    def generate(name, hostname="stage.test"):
        cert, key = tmp_path / f'{name}.pem', tmp_path / f'{name}.key'
        subprocess.run([
            'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
            '-keyout', str(key), '-out', str(cert), '-days', '1',
            '-subj', f'/CN={hostname}', '-addext', f'subjectAltName=DNS:{hostname}',
        ], check=True, capture_output=True)
        return cert, key
    return generate


@pytest.fixture
def running(tmp_path):
    servers = []
    store = Store(tmp_path / 'data')
    store.runtime.publish_status('stage', {'control_urls': ['http://stage.local:3502/control']})

    def start(**kwargs):
        server = Server(store, free_port(), **kwargs)
        servers.append(server)
        server.start()
        return server, store
    yield start
    for server in servers:
        server.close()
    store.close()


def http_status(server):
    with urlopen(f'http://127.0.0.1:{server.port}/api/stage/status', timeout=2) as reply:
        return json.load(reply)['stage']


@pytest.mark.parametrize('failure', ['missing', 'unreadable', 'expired', 'bind', 'encrypted'])
def test_tls_failure_keeps_http_running(running, certificate, monkeypatch, failure):
    cert, key = certificate('failure')
    tls_port = free_port()
    occupied = None
    if failure == 'missing':
        cert.unlink()
    elif failure == 'unreadable':
        monkeypatch.setattr(Server, '_tls_context', lambda self, *paths: (_ for _ in ()).throw(
            PermissionError('certificate unreadable')))
    elif failure == 'encrypted':
        encrypted = key.with_suffix('.encrypted')
        subprocess.run(['openssl', 'pkey', '-in', str(key), '-aes256',
                        '-passout', 'pass:synthetic-test-password', '-out', str(encrypted)],
                       check=True, capture_output=True)
        key = encrypted
    elif failure == 'expired':
        decode = ssl._ssl._test_decode_cert
        monkeypatch.setattr(ssl._ssl, '_test_decode_cert', lambda path: {
            **decode(path), 'notAfter': 'Jan  1 00:00:00 2000 GMT',
        })
    else:
        occupied = socket.socket()
        occupied.bind(('0.0.0.0', tls_port))
        occupied.listen()
    try:
        server, store = running(tls_cert=cert, tls_key=key, tls_port=tls_port)
        wait_for(lambda: store.runtime.status()['stage'].get('tls', {}).get('error'))
        status = http_status(server)
        assert status['tls']['active'] is False
        if failure == 'encrypted':
            assert 'Encrypted TLS keys are not supported' in status['tls']['error']
        assert status['control_urls'] == ['http://stage.local:3502/control']
        assert server.error is None
        assert server.thread.is_alive()
    finally:
        if occupied:
            occupied.close()


def test_http_only_does_not_load_tls(running, monkeypatch):
    def unexpected(self):
        pytest.fail('HTTP-only install loaded TLS')
    monkeypatch.setattr(Server, '_tls_context', unexpected)
    server, _ = running()
    assert 'tls' not in http_status(server)


async def test_https_websocket_reload_and_recovery(running, certificate):
    cert, key = certificate('first')
    other_cert, other_key = certificate('second')
    port = free_port()
    server, store = running(tls_cert=cert, tls_key=key, tls_port=port)
    wait_for(lambda: store.runtime.status()['stage'].get('tls', {}).get('active'))
    assert http_status(server)['control_urls'][0] == f'https://stage.test:{port}/control'

    async def peer_certificate():
        reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=unverified_context())
        peer = writer.get_extra_info('ssl_object').getpeercert(binary_form=True)
        writer.close()
        await writer.wait_closed()
        return peer

    before = await peer_certificate()
    async with aiohttp.ClientSession() as client:
        async with client.ws_connect(f'wss://127.0.0.1:{port}/ws', ssl=False) as ws:
            assert (await ws.receive_json())['type'] == 'state'
            cert.write_bytes(other_cert.read_bytes())
            key.write_bytes(other_key.read_bytes())
            await asyncio.sleep(2.3)
            assert await peer_certificate() != before
            assert not ws.closed
            assert http_status(server)['tls']['active'] is True
    cert.unlink()
    wait_for(lambda: store.runtime.status()['stage']['tls'].get('error'))
    assert http_status(server)['tls']['active'] is False
    cert.write_bytes(other_cert.read_bytes())
    wait_for(lambda: store.runtime.status()['stage']['tls']['active'])
    assert await peer_certificate() != before


def unverified_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


DEPLOY = Path(__file__).resolve().parents[2] / 'deploy'


def test_tls_installer_no_options_is_noop(tmp_path):
    script = (DEPLOY / 'install.sh').read_text()
    functions = script[script.index('check_tls_options()'):script.index('install_packages()')]
    result = subprocess.run(['bash', '-euc', functions + '''
        tls_hostname=''; tls_credentials=''
        apt-get() { exit 90; }
        certbot() { exit 91; }
        install() { exit 92; }
        systemctl() { exit 93; }
        check_tls_options
        prepare_tls
        install_tls
    '''], capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert not list(tmp_path.iterdir())
    assert 'AmbientCapabilities=' not in (DEPLOY / 'visualz.service').read_text()
    assert script.count('AmbientCapabilities=CAP_NET_BIND_SERVICE') == 1
    assert '--port 3502 --tls-cert' in script


def test_tls_hook_filters_unrelated_certificate():
    script = (DEPLOY / 'tls/visualz-deploy').read_text()
    # Replace the single configuration read; no host paths are accessed.
    script = script.replace('read -r hostname < /etc/visualz/tls-hostname', 'hostname=stage.test')
    result = subprocess.run(['bash', '-euc', script], env={'RENEWED_LINEAGE': '/other'},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def tls_sandbox(tmp_path, certificate):
    script = (DEPLOY / 'install.sh').read_text()
    functions = script[script.index('check_tls_options()'):script.index('install_packages()')]
    hook = (DEPLOY / 'tls/visualz-deploy').read_text()
    functions = functions.replace('/etc/', f'{tmp_path}/etc/').replace(
        '/usr/local/', f'{tmp_path}/usr/local/')
    hook = hook.replace('/etc/', f'{tmp_path}/etc/')
    source = tmp_path / 'source/deploy/tls'
    source.mkdir(parents=True)
    (source / 'visualz-deploy').write_text(hook)
    for name in ('check-credentials.py', 'configure-lineage.py',
                 'visualz-certbot-renew.service', 'visualz-certbot-renew.timer'):
        body = (DEPLOY / 'tls' / name).read_text().replace('/usr/local/', f'{tmp_path}/usr/local/')
        (source / name).write_text(body)
    (tmp_path / 'cloudflare.ini').write_text('dns_cloudflare_api_token = synthetic_default\n')
    wrapper = (DEPLOY / 'tls/visualz-certbot-renew').read_text().replace(
        '/etc/', f'{tmp_path}/etc/').replace('/usr/local/', f'{tmp_path}/usr/local/').replace(
        '/usr/bin/certbot', str(tmp_path / 'fake-certbot'))
    (source / 'visualz-certbot-renew').write_text(wrapper)
    prefix = r'''
        test_root=$1
        source_dir=$test_root/source
        tls_hostname=stage.test
        tls_credentials=$test_root/cloudflare.ini
        install() {
            local args=()
            while (($#)); do
                case "$1" in
                    -o|-g) shift 2 ;;
                    *) args+=("$1"); shift ;;
                esac
            done
            command install "${args[@]}"
        }
        chown() { :; }
        export -f install chown
        apt-get() { printf 'apt %s\n' "$*"; }
        systemctl() { printf 'systemctl %s\n' "$*"; }
        certbot() {
            printf 'certbot %s\n' "$*"
            mkdir -p "$test_root/etc/visualz/letsencrypt/live/visualz"
            cat "$issued_cert" > "$test_root/etc/visualz/letsencrypt/live/visualz/fullchain.pem"
            cat "$issued_key" > "$test_root/etc/visualz/letsencrypt/live/visualz/privkey.pem"
        }
    '''
    cert, key = certificate('issued')
    prefix += f'\nissued_cert={cert}\nissued_key={key}\n'
    prefix += 'python3() { ' + sys.executable + ' "$@"; }\n'
    return functions, prefix


def test_tls_install_and_renewal_hook_with_fake_certbot(tmp_path, tls_sandbox):
    functions, prefix = tls_sandbox
    result = subprocess.run(['bash', '-euc', functions + prefix + '\nprepare_tls\ninstall_tls\ncommit_tls_unit',
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'apt install -y certbot python3-certbot-dns-cloudflare' in result.stdout
    assert '--dns-cloudflare-credentials' in result.stdout
    assert 'systemctl enable --now visualz-certbot-renew.timer' in result.stdout
    current = tmp_path / 'etc/visualz/tls/current'
    first_pair = current.resolve()
    assert (current / 'privkey.pem').stat().st_mode & 0o777 == 0o640
    assert current.resolve().stat().st_mode & 0o777 == 0o750
    assert (current / 'privkey.pem').read_text() == (tmp_path / 'issued.key').read_text()
    unit = (tmp_path / 'etc/systemd/system/visualz.service.d/tls.conf').read_text()
    assert unit.count('AmbientCapabilities=CAP_NET_BIND_SERVICE') == 1
    assert '--tls-port 443' in unit
    renewal = subprocess.run([
        'bash', '-euc', prefix + '\nRENEWED_LINEAGE="' + str(tmp_path)
        + '/etc/visualz/letsencrypt/live/visualz" "' + str(tmp_path)
        + '/etc/visualz/letsencrypt/renewal-hooks/deploy/visualz"', 'fixture', str(tmp_path),
    ], capture_output=True, text=True)
    assert renewal.returncode == 0, renewal.stderr
    assert current.resolve() != first_pair
    assert (first_pair / 'privkey.pem').read_text() == (tmp_path / 'issued.key').read_text()


@pytest.mark.parametrize('body', [
    'SYNTHETIC_TOKEN_NEVER_PRINT',
    'dns_cloudflare_api_token = SYNTHETIC_TOKEN_NEVER_PRINT\nunknown = bad',
    'dns_cloudflare_api_token = SYNTHETIC_TOKEN_NEVER_PRINT\ndns_cloudflare_api_token = again',
    '[section]\ndns_cloudflare_api_token = SYNTHETIC_TOKEN_NEVER_PRINT',
    'dns_cloudflare_api_token = "SYNTHETIC_TOKEN_NEVER_PRINT',
])
def test_bad_credentials_never_reach_certbot(tmp_path, body):
    credentials = tmp_path / 'cloudflare.ini'
    credentials.write_text(body)
    script = (DEPLOY / 'install.sh').read_text()
    functions = script[script.index('check_tls_options()'):script.index('install_packages()')]
    result = subprocess.run(['bash', '-euc', functions + '''
        fail() { echo "$*" >&2; exit 1; }
        platform=ubuntu
        tls_hostname=stage.test
        tls_credentials=$1/cloudflare.ini
        source_dir=$2
        stat() { echo 0:600; }
        test_root=$1
        apt-get() { :; }
        certbot() { touch "$test_root/certbot-called"; exit 99; }
        check_tls_options
        prepare_tls
    ''', 'fixture', str(tmp_path), str(DEPLOY.parent)], capture_output=True, text=True)
    assert result.returncode == 1
    assert result.stderr.strip() == 'visualz install: invalid Cloudflare credentials format'
    assert 'SYNTHETIC_TOKEN_NEVER_PRINT' not in result.stdout + result.stderr
    assert not (tmp_path / 'certbot-called').exists()


def test_valid_token_format(tmp_path):
    credentials = tmp_path / 'cloudflare.ini'
    credentials.write_text('# optional comment\n\ndns_cloudflare_api_token = synthetic_value-123\n')
    result = subprocess.run(['python3', str(DEPLOY / 'tls/check-credentials.py'), str(credentials)],
                            capture_output=True, text=True)
    assert result.returncode == 0
    assert not result.stdout + result.stderr


@pytest.mark.parametrize('failure', ['issuance', 'unusable'])
def test_failed_issuance_does_not_touch_running_install(tmp_path, tls_sandbox, failure):
    functions, prefix = tls_sandbox
    unit = tmp_path / 'existing-unit'
    unit.write_text('existing running install')
    script = (DEPLOY / 'install.sh').read_text()
    upgrade = script.split('# Run read-only preflights', 1)[1].split('if [[ -n $wifi_ssid ]]', 1)[0]
    upgrade = upgrade[upgrade.index('check_control_port\n'):]
    stubs = '''
        platform=ubuntu
        check_control_port() { :; }
        check_tls_options() { :; }
        install_packages() { :; }
        certbot() { return 42; }
        install_service() { echo changed > "$test_root/existing-unit"; }
        systemctl() { echo touched >> "$test_root/service-actions"; }
    '''
    if failure == 'unusable':
        stubs += '''
            certbot() {
                mkdir -p "$test_root/etc/visualz/letsencrypt/live/visualz"
                echo invalid > "$test_root/etc/visualz/letsencrypt/live/visualz/fullchain.pem"
                echo invalid > "$test_root/etc/visualz/letsencrypt/live/visualz/privkey.pem"
            }
        '''
    result = subprocess.run(['bash', '-euc', functions + prefix + stubs + upgrade,
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == (42 if failure == 'issuance' else 1)
    if failure == 'unusable':
        assert result.stderr.strip() == 'visualz install: issued TLS certificate or key is unusable'
    assert unit.read_text() == 'existing running install'
    assert not (tmp_path / 'service-actions').exists()
    assert not (tmp_path / 'etc/systemd').exists()


async def test_rotation_during_decode_pins_one_generation(tmp_path, certificate, running, monkeypatch):
    first_cert, first_key = certificate('generation-a', 'first.test')
    next_cert, next_key = certificate('generation-b', 'second.test')
    for name, cert, key in [('a', first_cert, first_key), ('b', next_cert, next_key)]:
        directory = tmp_path / name
        directory.mkdir()
        (directory / 'fullchain.pem').write_bytes(cert.read_bytes())
        (directory / 'privkey.pem').write_bytes(key.read_bytes())
    current = tmp_path / 'current'
    current.symlink_to(tmp_path / 'a', target_is_directory=True)
    decode = ssl._ssl._test_decode_cert

    def rotate(path):
        result = decode(path)
        if current.resolve() == tmp_path / 'a':
            new_link = tmp_path / 'new'
            new_link.symlink_to(tmp_path / 'b', target_is_directory=True)
            new_link.replace(current)
        return result

    monkeypatch.setattr(ssl._ssl, '_test_decode_cert', rotate)
    port = free_port()
    server, store = running(tls_cert=current / 'fullchain.pem',
                            tls_key=current / 'privkey.pem', tls_port=port)
    wait_for(lambda: store.runtime.status()['stage'].get('tls', {}).get('active'))
    assert http_status(server)['control_urls'][0] == f'https://first.test:{port}/control'
    reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=unverified_context())
    assert writer.get_extra_info('ssl_object').getpeercert(binary_form=True) == ssl.PEM_cert_to_DER_cert(
        first_cert.read_text())
    writer.close()
    await writer.wait_closed()
    wait_for(lambda: store.runtime.status()['stage']['control_urls'][0]
             == f'https://second.test:{port}/control')
    assert http_status(server)['tls']['active']


@pytest.mark.skipif(os.geteuid() == 0, reason='root can read mode 000 files')
def test_key_permission_change_without_mtime_change(running, certificate):
    cert, key = certificate('permission')
    server, store = running(tls_cert=cert, tls_key=key, tls_port=free_port())
    wait_for(lambda: store.runtime.status()['stage'].get('tls', {}).get('active'))
    before = key.stat()
    key.chmod(0)
    try:
        assert key.stat().st_mtime_ns == before.st_mtime_ns
        assert key.stat().st_size == before.st_size
        wait_for(lambda: store.runtime.status()['stage']['tls'].get('error'))
        assert http_status(server)['tls']['active'] is False
    finally:
        key.chmod(0o600)


def test_overlapping_hooks_publish_their_own_pairs(tmp_path, tls_sandbox):
    functions, prefix = tls_sandbox
    setup = subprocess.run(['bash', '-euc', functions + prefix + '\nprepare_tls\ninstall_tls',
                            'fixture', str(tmp_path)], capture_output=True, text=True)
    assert setup.returncode == 0, setup.stderr
    barrier = '''
        mv() {
            echo "$RUN" >> "$test_root/renames"
            printf '%s:%s\n' "$RUN" "$(readlink "$2")" >> "$test_root/pairs"
            if [[ $RUN == first ]]; then
                touch "$test_root/first-ready"
                while [[ ! -e $test_root/release ]]; do sleep 0.02; done
            fi
            command mv "$@"
        }
        export -f mv
        export RUN test_root
        RENEWED_LINEAGE="$test_root/etc/visualz/letsencrypt/live/visualz" \\
            "$test_root/etc/visualz/letsencrypt/renewal-hooks/deploy/visualz"
    '''
    first = subprocess.Popen(['bash', '-euc', prefix + '\nRUN=first\n' + barrier,
                              'fixture', str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second = None
    try:
        wait_for(lambda: (tmp_path / 'first-ready').exists())
        second = subprocess.Popen(['bash', '-euc', prefix + '\nRUN=second\n' + barrier,
                                   'fixture', str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        time.sleep(0.2)
        assert second.poll() is None
        assert (tmp_path / 'renames').read_text() == 'first\n'
        (tmp_path / 'release').touch()
        out, err = first.communicate(timeout=5)
        assert first.returncode == 0, err.decode()
        out, err = second.communicate(timeout=5)
        assert second.returncode == 0, err.decode()
        assert (tmp_path / 'renames').read_text() == 'first\nsecond\n'
        pairs = dict(line.split(':', 1) for line in (tmp_path / 'pairs').read_text().splitlines())
        assert Path(pairs['first']).exists()
        assert Path(pairs['second']) == (tmp_path / 'etc/visualz/tls/current').resolve()
        assert pairs['first'] != pairs['second']
        assert not list((tmp_path / 'etc/visualz/tls').glob('.deploy-*'))
        assert len(list((tmp_path / 'etc/visualz/tls').glob('cert-*'))) == 3
    finally:
        (tmp_path / 'release').touch()
        for child in (first, second):
            if child and child.poll() is None:
                child.kill()
                child.communicate()


@pytest.mark.parametrize('invocation', ['manual', 'scheduled'])
def test_renewal_validates_replaced_credentials(tmp_path, tls_sandbox, invocation):
    functions, prefix = tls_sandbox
    credentials = tmp_path / 'cloudflare.ini'
    credentials.write_text('dns_cloudflare_api_token = synthetic_valid_value\n')
    setup = subprocess.run(['bash', '-euc', functions + prefix + '\nprepare_tls\ninstall_tls',
                            'fixture', str(tmp_path)], capture_output=True, text=True)
    assert setup.returncode == 0, setup.stderr
    fake = tmp_path / 'fake-certbot'
    fake.write_text(f"""#!/bin/bash
printf '%s\\n' "$*" > "{tmp_path / 'certbot-called'}"
""")
    fake.chmod(0o755)
    wrapper = str(tmp_path / 'usr/local/sbin/visualz-certbot-renew')
    unit = (tmp_path / 'etc/systemd/system/visualz-certbot-renew.service').read_text()
    if invocation == 'scheduled':
        command = shlex.split(next(line.removeprefix('ExecStart=') for line in unit.splitlines()
                                   if line.startswith('ExecStart=') and line != 'ExecStart='))
        assert command == [wrapper, '-q']
    else:
        command = [wrapper, '--dry-run', '--run-deploy-hooks']
    valid = subprocess.run(command, capture_output=True, text=True)
    assert valid.returncode == 0, valid.stderr
    assert (tmp_path / 'certbot-called').read_text().strip() == 'renew --cert-name visualz --config-dir ' + str(tmp_path / 'etc/visualz/letsencrypt') + ' --work-dir /var/lib/visualz-certbot --logs-dir /var/log/visualz-certbot ' + ' '.join(command[1:])
    (tmp_path / 'certbot-called').unlink()
    (tmp_path / 'etc/visualz/cloudflare.ini').write_text('SYNTHETIC_ROTATED_TOKEN_NEVER_PRINT\n')
    invalid = subprocess.run(command, capture_output=True, text=True)
    assert invalid.returncode != 0
    assert not (tmp_path / 'certbot-called').exists()
    assert 'SYNTHETIC_ROTATED_TOKEN_NEVER_PRINT' not in invalid.stdout + invalid.stderr
    assert invalid.stderr.strip() == 'visualz install: invalid Cloudflare credentials format'


@pytest.mark.parametrize('failure', ['hook', 'timer'])
def test_tls_deployment_failure_keeps_existing_service_running(tmp_path, tls_sandbox, failure):
    functions, prefix = tls_sandbox
    script = (DEPLOY / 'install.sh').read_text()
    service = script[script.index('install_service()'):script.index('# Run read-only preflights')]
    service = service.replace('/etc/', f'{tmp_path}/etc/').replace(
        '/opt/', f'{tmp_path}/opt/').replace('/var/', f'{tmp_path}/var/')
    unit = tmp_path / 'etc/systemd/system/visualz.service'
    unit.parent.mkdir(parents=True)
    old_unit = '[Service]\nExecStart=/usr/bin/python3 -m visualz --data-dir /var/lib/visualz/data --port 3502\n'
    unit.write_text(old_unit)
    old_main = tmp_path / 'opt/visualz/visualz/__main__.py'
    old_main.parent.mkdir(parents=True)
    old_main.write_text('import argparse\np=argparse.ArgumentParser()\np.add_argument("--port")\np.add_argument("--data-dir")\np.parse_args()\n')
    udev = tmp_path / 'source/deploy/udev'
    udev.mkdir()
    (udev / '99-visualz-dmx.rules').write_text('test rule')
    stubs = '''
        check_install_paths() { :; }
        getent() { return 0; }
        id() { return 0; }
        usermod() { :; }
        udevadm() { :; }
        systemctl() {
            printf '%s\\n' "$*" >> "$test_root/service-actions"
            if [[ "$*" == 'stop visualz.service' ]]; then touch "$test_root/stopped"; fi
    '''
    if failure == 'timer':
        stubs += "        if [[ \"$*\" == 'enable --now visualz-certbot-renew.timer' ]]; then return 42; fi\n"
    stubs += '        return 0\n    }\n'
    if failure == 'hook':
        (tmp_path / 'source/deploy/tls/visualz-deploy').write_text('#!/bin/bash\nexit 42\n')
    result = subprocess.run(['bash', '-euc', functions + service + prefix + stubs
                             + '\nprepare_tls\ninstall_service', 'fixture', str(tmp_path)],
                            capture_output=True, text=True)
    assert result.returncode == 42, result.stderr
    assert unit.read_text() == old_unit
    dropin = tmp_path / 'etc/systemd/system/visualz.service.d/tls.conf'
    assert not dropin.exists()
    command = shlex.split(unit.read_text().split('ExecStart=', 1)[1].strip())
    parsed = subprocess.run([sys.executable, str(old_main), *command[3:]], capture_output=True)
    assert parsed.returncode == 0, parsed.stderr
    assert not (tmp_path / 'stopped').exists()
    if (tmp_path / 'service-actions').exists():
        assert 'stop visualz.service' not in (tmp_path / 'service-actions').read_text()


def test_symlink_loop_reports_error_and_recovers_on_python311(tmp_path, certificate, running):
    cert, key = certificate('loop-recovery')
    generation = tmp_path / 'generation'
    generation.mkdir()
    (generation / 'fullchain.pem').write_bytes(cert.read_bytes())
    (generation / 'privkey.pem').write_bytes(key.read_bytes())
    current = tmp_path / 'current'
    current.symlink_to(generation, target_is_directory=True)
    server, store = running(tls_cert=current / 'fullchain.pem',
                            tls_key=current / 'privkey.pem', tls_port=free_port())
    wait_for(lambda: store.runtime.status()['stage'].get('tls', {}).get('active'))
    current.unlink()
    current.symlink_to(current)
    if sys.version_info[:2] == (3, 11):
        with pytest.raises(RuntimeError):
            current.resolve(strict=True)
    wait_for(lambda: store.runtime.status()['stage']['tls'].get('error'))
    assert 'Cannot resolve TLS paths' in http_status(server)['tls']['error']
    assert http_status(server)['tls']['active'] is False
    current.unlink()
    current.symlink_to(generation, target_is_directory=True)
    wait_for(lambda: store.runtime.status()['stage']['tls']['active'])
    assert http_status(server)['tls']['error'] is None


def test_kept_lineage_uses_promoted_credentials_for_issuance_and_renewal(tmp_path, tls_sandbox):
    functions, prefix = tls_sandbox
    old = tmp_path / 'retired.ini'
    old.write_text('SYNTHETIC_UNCHECKED_TOKEN_NEVER_PRINT\n')
    lineage = tmp_path / 'etc/visualz/letsencrypt/renewal/visualz.conf'
    lineage.parent.mkdir(parents=True)
    saved = f'version = 2.9.0\n[renewalparams]\nauthenticator = dns-cloudflare\ndns_cloudflare_credentials = {old}\n'
    lineage.write_text(saved)
    generation = tmp_path / 'etc/visualz/letsencrypt/live/visualz'
    generation.mkdir(parents=True)
    (generation / 'fullchain.pem').write_bytes((tmp_path / 'issued.pem').read_bytes())
    (generation / 'privkey.pem').write_bytes((tmp_path / 'issued.key').read_bytes())
    canonical = tmp_path / 'etc/visualz/cloudflare.ini'
    global_overrides = tmp_path / 'etc/systemd/system/certbot.service.d'
    global_overrides.mkdir(parents=True)
    (global_overrides / 'visualz.conf').write_text('old Visualz override')
    (global_overrides / 'other.conf').write_text('unrelated override')
    calls = tmp_path / 'calls'
    fake = tmp_path / 'fake-certbot'
    fake.write_text(f'''#!{sys.executable}
import configparser
from pathlib import Path
import sys
config = configparser.ConfigParser(interpolation=None)
config.read_string('[lineage]\\n' + Path({str(lineage)!r}).read_text())
path = config.get('renewalparams', 'dns_cloudflare_credentials')
assert path == {str(canonical)!r}
assert Path(path).read_text().startswith('dns_cloudflare_api_token = ')
assert sys.argv[sys.argv.index('--cert-name') + 1] == 'visualz'
assert sys.argv[sys.argv.index('--config-dir') + 1] == {str(tmp_path / 'etc/visualz/letsencrypt')!r}
with Path({str(calls)!r}).open('a') as output:
    output.write(path + '\\n')
''')
    fake.chmod(0o755)
    # An existing, not-due certificate returns without saving new plugin options.
    prefix += '\ncertbot() { "$test_root/fake-certbot" "$@"; }\n'
    result = subprocess.run(['bash', '-euc', functions + prefix + '\nprepare_tls\ninstall_tls',
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert canonical.read_text() == (tmp_path / 'cloudflare.ini').read_text()
    assert canonical.stat().st_mode & 0o777 == 0o600
    assert calls.read_text().splitlines() == [str(canonical)]
    assert 'SYNTHETIC_UNCHECKED_TOKEN_NEVER_PRINT' not in result.stdout + result.stderr
    # Even an old config restored during rollback is repaired before manual renewal.
    lineage.write_text(saved)
    renewed = subprocess.run([str(tmp_path / 'usr/local/sbin/visualz-certbot-renew'), '--dry-run'],
                             capture_output=True, text=True)
    assert renewed.returncode == 0, renewed.stderr
    assert calls.read_text().splitlines() == [str(canonical)] * 2
    assert 'SYNTHETIC_UNCHECKED_TOKEN_NEVER_PRINT' not in renewed.stdout + renewed.stderr
    assert not (global_overrides / 'visualz.conf').exists()
    assert (global_overrides / 'other.conf').read_text() == 'unrelated override'
    timer = (tmp_path / 'etc/systemd/system/visualz-certbot-renew.timer').read_text()
    assert 'OnCalendar=' in timer
    assert 'Unit=certbot.service' not in timer


def test_tls_unit_reload_failure_restores_previous_dropin(tmp_path, tls_sandbox):
    functions, prefix = tls_sandbox
    target = tmp_path / 'etc/systemd/system/visualz.service.d/tls.conf'
    target.parent.mkdir(parents=True)
    target.write_text('[Service]\nExecStart=old command\n')
    result = subprocess.run(['bash', '-euc', functions + prefix
                             + '\nsystemctl() { return 42; }\ncommit_tls_unit',
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 42, result.stderr
    assert 'recovery daemon-reload failed' in result.stderr
    assert 'recovery restart of visualz.service failed' in result.stderr
    assert 'TLS daemon-reload failed (exit 42)' in result.stderr
    assert target.read_text() == '[Service]\nExecStart=old command\n'


@pytest.mark.parametrize('recovery_fails', [False, True])
def test_complete_install_restarts_restored_unit_after_final_reload_failure(
    tmp_path, tls_sandbox, recovery_fails,
):
    functions, prefix = tls_sandbox
    script = (DEPLOY / 'install.sh').read_text()
    service = script[script.index('install_service()'):script.index('# Run read-only preflights')]
    service = service.replace('/etc/', f'{tmp_path}/etc/').replace(
        '/opt/', f'{tmp_path}/opt/').replace('/var/', f'{tmp_path}/var/')
    unit_text = '[Service]\nExecStart=/usr/bin/python3 -m visualz --port 3502\n'
    unit = tmp_path / 'etc/systemd/system/visualz.service'
    unit.parent.mkdir(parents=True)
    unit.write_text(unit_text)
    source = tmp_path / 'source'
    (source / 'deploy/visualz.service').write_text(unit_text)
    (source / 'deploy/udev').mkdir()
    (source / 'deploy/udev/99-visualz-dmx.rules').write_text('test rule')
    (tmp_path / 'running').touch()
    stubs = r'''
        check_install_paths() { :; }
        getent() { return 0; }
        id() { return 0; }
        usermod() { :; }
        udevadm() { :; }
        rsync() { :; }
        systemctl() {
            echo "$*" >> "$test_root/actions"
            case "$*" in
                'stop visualz.service') rm "$test_root/running" ;;
                daemon-reload)
                    if [[ -e $test_root/etc/systemd/system/visualz.service.d/tls.conf ]]; then
                        touch "$test_root/final-reload-failed"
                        return 42
                    fi ;;
                'restart visualz.service')
                    test -e "$test_root/final-reload-failed" || return 44
                    test ! -e "$test_root/etc/systemd/system/visualz.service.d/tls.conf" || return 44
                    grep -q -- '--port 3502' "$test_root/etc/systemd/system/visualz.service" || return 44
                    if [[ $recovery_fails == true ]]; then return 43; fi
                    touch "$test_root/running" ;;
            esac
            return 0
        }
    '''
    stubs += '\nrecovery_fails=' + str(recovery_fails).lower() + '\n'
    result = subprocess.run(['bash', '-euc', functions + service + prefix + stubs
                             + '\nprepare_tls\ninstall_service', 'fixture', str(tmp_path)],
                            capture_output=True, text=True)
    assert result.returncode == 42, result.stderr
    assert 'TLS daemon-reload failed (exit 42)' in result.stderr
    assert unit.read_text() == unit_text
    assert (tmp_path / 'running').exists() is not recovery_fails
    actions = (tmp_path / 'actions').read_text().splitlines()
    assert actions[-3:] == ['daemon-reload', 'daemon-reload', 'restart visualz.service']
    if recovery_fails:
        assert 'recovery restart of visualz.service failed' in result.stderr
    else:
        assert 'recovery restart of visualz.service failed' not in result.stderr
