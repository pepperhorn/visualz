from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize(('architecture', 'provider', 'status'), [
    ('amd64', '', ''),
    ('amd64', 'intel-media-va-driver-non-free:amd64', 'installed'),
    ('amd64', 'intel-media-va-driver:amd64', 'installed'),
    ('amd64', 'vendor-ihd-driver:amd64', 'installed'),
    ('amd64', 'intel-media-va-driver-non-free:amd64', 'config-files'),
    ('arm64', '', ''),
    ('armhf', '', ''),
])
def test_va_driver_packages_are_amd64_only(architecture, provider, status):
    script = (Path(__file__).resolve().parents[1] / 'deploy/install.sh').read_text()
    function = script[script.index('install_packages()'):script.index('configure_pi()')]
    result = subprocess.run(['bash', '-euc', function + '''
        architecture=$1; provider=$2; status=$3
        dpkg() { [[ "$*" == --print-architecture ]]; printf '%s\\n' "$architecture"; }
        dpkg-query() {
            [[ $architecture == amd64 ]] || exit 90
            case $1 in
                -S)
                    [[ $2 == '*/iHD_drv_video.so' ]] || exit 91
                    [[ -n $provider ]] || return 1
                    printf '%s: /usr/lib/x86_64-linux-gnu/dri/iHD_drv_video.so\\n' "$provider"
                    ;;
                -W)
                    [[ $2 == '-f=${db:Status-Status}' && $3 == "$provider" ]] || exit 92
                    printf '%s' "$status"
                    ;;
                *) exit 93 ;;
            esac
        }
        apt-get() { printf '%s\\n' "$*"; }
        install_packages
    ''', 'test-install-packages', architecture, provider, status],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    commands = result.stdout.splitlines()
    assert commands[0] == 'update'
    assert 'ffmpeg' in commands[1].split()
    assert 'python3' in commands[1].split()
    assert 'rsync' in commands[1].split()
    if architecture == 'amd64' and status == 'installed':
        assert commands[2:] == ['install -y vainfo']
    elif architecture == 'amd64':
        assert commands[2:] == ['install -y intel-media-va-driver vainfo']
    else:
        assert len(commands) == 2
