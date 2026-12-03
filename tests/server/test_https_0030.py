"""Optional TLS must never take the HTTP control server down."""

import asyncio
import json
from pathlib import Path
import socket
import ssl
import subprocess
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
    def generate(name):
        cert, key = tmp_path / f'{name}.pem', tmp_path / f'{name}.key'
        subprocess.run([
            'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
            '-keyout', str(key), '-out', str(cert), '-days', '1',
            '-subj', '/CN=stage.test', '-addext', 'subjectAltName=DNS:stage.test',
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


@pytest.mark.parametrize('failure', ['missing', 'unreadable', 'expired', 'bind'])
def test_tls_failure_keeps_http_running(running, certificate, monkeypatch, failure):
    cert, key = certificate('failure')
    tls_port = free_port()
    occupied = None
    if failure == 'missing':
        cert.unlink()
    elif failure == 'unreadable':
        monkeypatch.setattr(Server, '_tls_context', lambda self: (_ for _ in ()).throw(
            PermissionError('certificate unreadable')))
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


def test_tls_install_and_renewal_hook_with_fake_certbot(tmp_path):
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
            printf 'test certificate' > "$test_root/etc/letsencrypt/live/stage.test/fullchain.pem"
            printf 'test key' > "$test_root/etc/letsencrypt/live/stage.test/privkey.pem"
        }
    '''
    result = subprocess.run(['bash', '-euc', functions + prefix + '\ninstall_tls',
                             'fixture', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'apt install -y certbot python3-certbot-dns-cloudflare' in result.stdout
    assert '--dns-cloudflare-credentials' in result.stdout
    assert 'systemctl enable --now certbot.timer' in result.stdout
    current = tmp_path / 'etc/visualz/tls/current'
    first_pair = current.resolve()
    assert (current / 'privkey.pem').stat().st_mode & 0o777 == 0o640
    assert current.resolve().stat().st_mode & 0o777 == 0o750
    assert (current / 'privkey.pem').read_text() == 'test key'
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
    assert (first_pair / 'privkey.pem').read_text() == 'test key'
