#!/bin/bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: sudo bash deploy/install.sh [--wifi-ssid NAME]
Install this checkout on Raspberry Pi OS Lite Bookworm (32-bit, Pi 2/3)
or Ubuntu Server 24.04+ (x86-64). Enables visualz for the next boot.
Optional Wi-Fi uses NetworkManager's interactive password prompt.
Run on the target only after its hardware smoke test passes. Does not reboot.
HELP
}

fail() { echo "visualz install: $*" >&2; exit 1; }

wifi_ssid=''
while (($#)); do
    case "$1" in
        --wifi-ssid)
            (($# >= 2)) && [[ -n $2 ]] || fail '--wifi-ssid needs a name'
            wifi_ssid=$2
            shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ $EUID == 0 ]] || fail 'run as root with sudo'
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=deploy/install-paths.sh
source "$source_dir/deploy/install-paths.sh"
check_install_paths /opt/visualz "$source_dir"
[[ -d $source_dir/visualz && -d $source_dir/web ]] || fail 'incomplete checkout'
# shellcheck source=/dev/null
source /etc/os-release
platform=''
if [[ -r /proc/device-tree/model ]] && [[ $(tr -d '\0' < /proc/device-tree/model) == Raspberry\ Pi* ]]; then
    model=$(tr -d '\0' < /proc/device-tree/model)
    [[ $model == Raspberry\ Pi\ 2* || $model == Raspberry\ Pi\ 3* ]] || fail 'only Pi 2/3 are supported'
    [[ ${VERSION_CODENAME:-} == bookworm && $(dpkg --print-architecture) == armhf ]] || fail 'use Raspberry Pi OS Lite Bookworm 32-bit'
    platform=pi
    [[ -f /boot/firmware/config.txt ]] || fail 'missing Bookworm boot config'
elif [[ ${ID:-} == ubuntu && $(dpkg --print-architecture) == amd64 ]]; then
    dpkg --compare-versions "${VERSION_ID:-0}" ge 24.04 || fail 'use Ubuntu Server 24.04 or newer'
    platform=ubuntu
else
    fail 'unsupported OS or board; see docs/guides/pi-setup.md'
fi
[[ -d /run/systemd/system ]] || fail 'systemd must be running'
if [[ -n $wifi_ssid ]]; then
    [[ -t 0 ]] || fail 'Wi-Fi setup needs an interactive terminal'
    # Do not take over Ubuntu netplan/networkd-managed networking.
    if ! command -v nmcli >/dev/null || ! systemctl is-active --quiet NetworkManager; then
        fail 'configure NetworkManager first, or omit --wifi-ssid and keep existing networking'
    fi
fi

check_control_port() {
    python3 - <<'CHECK_PORT'
import re
import subprocess
import sys


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def unit_property(unit, name):
    result = subprocess.run(
        ["systemctl", "show", unit, "-p", "LoadState", "-p", name],
        capture_output=True, text=True,
    )
    properties = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if properties.get("LoadState") == "not-found":
        return ""
    result.check_returncode()
    return properties[name]


def conflict(reason):
    sys.exit(
        f"visualz install: {reason}; free TCP port 3502 before retrying. "
        "For a recorder conflict, follow docs/guides/recording.md rollback, then "
        "rerun deploy/recorder-install.sh with the original hardware/USB options "
        "and --port <other> (for example 5212)."
    )


try:
    recorder = unit_property("visualz-recorder.service", "ExecStart")
    if re.search(r"--port(?:=|\s+)3502(?:\s|;|$)", recorder):
        conflict("installed visualz-recorder.service is configured on port 3502")
    listeners = output("ss", "-H", "-ltnp", "sport = :3502")
    if listeners:
        visualz_pid = unit_property("visualz.service", "MainPID")
        for listener in listeners.splitlines():
            owners = re.findall(r"pid=(\d+)", listener)
            if not owners or visualz_pid == "0" or any(pid != visualz_pid for pid in owners):
                conflict(f"non-Visualz or unidentified listener on port 3502: {listener}")
except (OSError, subprocess.CalledProcessError) as exc:
    sys.exit(f"visualz install: cannot check TCP port 3502 before making changes: {exc}")
CHECK_PORT
}

install_packages() {
    apt-get update
    apt-get install -y python3 python3-aiohttp python3-jsonschema python3-pil \
        python3-serial python3-numpy python3-pygame python3-opengl python3-alsaaudio \
        libsdl2-2.0-0 libgles2 libegl1 libgl1-mesa-dri libgbm1 \
        ffmpeg v4l-utils alsa-utils avahi-daemon rsync
}

configure_pi() {
    python3 "$source_dir/deploy/configure-pi.py" /boot/firmware
}

install_service() {
    check_install_paths /opt/visualz "$source_dir"
    for group in video render audio input dialout; do
        getent group "$group" >/dev/null || groupadd --system "$group"
    done
    if ! id visualz >/dev/null 2>&1; then
        useradd --system --user-group --home-dir /var/lib/visualz --shell /usr/sbin/nologin visualz
    fi
    usermod -a -G video,render,audio,input,dialout visualz
    install -d -m 0755 /etc/udev/rules.d
    install -m 0644 "$source_dir/deploy/udev/99-visualz-dmx.rules" /etc/udev/rules.d/99-visualz-dmx.rules
    udevadm control --reload-rules
    udevadm trigger --subsystem-match=tty
    # Stop before replacing code; leave persistent state untouched.
    systemctl stop visualz.service 2>/dev/null || true
    install -d -m 0755 /opt/visualz
    for directory in visualz web tools; do
        install -d -m 0755 "/opt/visualz/$directory"
        rsync -a --delete --exclude='__pycache__' --chown=root:root \
            --chmod=D755,F644 "$source_dir/$directory/" "/opt/visualz/$directory/"
    done
    install -d -o visualz -g visualz -m 0750 /var/lib/visualz
    install -m 0644 "$source_dir/deploy/visualz.service" /etc/systemd/system/visualz.service
    systemctl daemon-reload
    systemctl enable visualz.service
    systemctl enable --now avahi-daemon.service
}

# Run read-only preflights before apt or other target changes.
check_control_port
[[ $platform != pi ]] || python3 "$source_dir/deploy/configure-pi.py" --check /boot/firmware
install_packages
[[ $platform != pi ]] || configure_pi
install_service
if [[ -n $wifi_ssid ]]; then
    nmcli --ask device wifi connect "$wifi_ssid"
fi
printf 'Installed. Reboot when ready. Control: http://%s.local:3502/control\n' "$(hostname)"
echo 'The stage owns tty1 after reboot. Keep SSH or tty2 available for maintenance.'
