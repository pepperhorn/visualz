from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize('architecture', ['amd64', 'arm64', 'armhf'])
def test_va_driver_packages_are_amd64_only(architecture):
    script = (Path(__file__).resolve().parents[1] / 'deploy/install.sh').read_text()
    function = script[script.index('install_packages()'):script.index('configure_pi()')]
    result = subprocess.run(['bash', '-euc', function + '''
        architecture=$1
        dpkg() { [[ "$*" == --print-architecture ]]; printf '%s\\n' "$architecture"; }
        apt-get() { printf '%s\\n' "$*"; }
        install_packages
    ''', 'test-install-packages', architecture],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    commands = result.stdout.splitlines()
    assert commands[0] == 'update'
    assert 'ffmpeg' in commands[1].split()
    assert 'python3' in commands[1].split()
    assert 'rsync' in commands[1].split()
    if architecture == 'amd64':
        assert commands[2:] == ['install -y intel-media-va-driver vainfo']
    else:
        assert len(commands) == 2
