"""Optional TLS must never take the HTTP control server down."""

import asyncio
import json
import os
from pathlib import Path
import socket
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
    functions = functions.replace('/etc/', f'{tmp_path}/etc/')
    hook = hook.replace('/etc/', f'{tmp_path}/etc/')
    source = tmp_path / 'source/deploy/tls'
    source.mkdir(parents=True)
    (source / 'visualz-deploy').write_text(hook)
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
            mkdir -p "$test_root/etc/letsencrypt/live/stage.test"
            cat "$issued_cert" > "$test_root/etc/letsencrypt/live/stage.test/fullchain.pem"
            cat "$issued_key" > "$test_root/etc/letsencrypt/live/stage.test/privkey.pem"
        }
    '''
    cert, key = certificate('issued')
    prefix += f'\nissued_cert={cert}\nissued_key={key}\n'
    prefix += 'python3() { ' + sys.executable + ' "$@"; }\n'
    return functions, prefix


def test_tls_install_and_renewal_hook_with_fake_certbot(tmp_path, tls_sandbox):
    functions, prefix = tls_sandbox
    result = subprocess.run(['bash', '-euc', functions + prefix + '\nprepare_tls\ninstall_tls',
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'apt install -y certbot python3-certbot-dns-cloudflare' in result.stdout
    assert '--dns-cloudflare-credentials' in result.stdout
    assert 'systemctl enable --now certbot.timer' in result.stdout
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
        + '/etc/letsencrypt/live/stage.test" "' + str(tmp_path)
        + '/etc/letsencrypt/renewal-hooks/deploy/visualz"', 'fixture', str(tmp_path),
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
                mkdir -p "$test_root/etc/letsencrypt/live/stage.test"
                echo invalid > "$test_root/etc/letsencrypt/live/stage.test/fullchain.pem"
                echo invalid > "$test_root/etc/letsencrypt/live/stage.test/privkey.pem"
            }
        '''
    result = subprocess.run(['bash', '-euc', functions + prefix + stubs + upgrade,
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == (42 if failure == 'issuance' else 1)
    if failure == 'unusable':
        assert result.stderr.strip() == 'visualz install: issued TLS certificate or key is unusable'
    assert unit.read_text() == 'existing running install'
    assert not (tmp_path / 'service-actions').exists()
    if failure == 'issuance':
        assert not (tmp_path / 'etc').exists()
    else:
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
        RENEWED_LINEAGE="$test_root/etc/letsencrypt/live/stage.test" \\
            "$test_root/etc/letsencrypt/renewal-hooks/deploy/visualz"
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
