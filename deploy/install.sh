#!/bin/bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: sudo bash deploy/install.sh [--wifi-ssid NAME]
       [--tls-hostname HOST --tls-credentials /path/to/cloudflare.ini]
Install this checkout on Raspberry Pi OS Lite Bookworm (32-bit, Pi 2/3)
or Ubuntu Server 24.04+ (x86-64). Enables visualz for the next boot.
Optional Wi-Fi uses NetworkManager's interactive password prompt.
Run on the target only after its hardware smoke test passes. Does not reboot.
HELP
}

fail() { echo "visualz install: $*" >&2; exit 1; }

wifi_ssid=''
tls_hostname=''
tls_credentials=''
while (($#)); do
    case "$1" in
        --wifi-ssid)
            (($# >= 2)) && [[ -n $2 ]] || fail '--wifi-ssid needs a name'
            wifi_ssid=$2
            shift 2 ;;
        --tls-hostname|--tls-credentials)
            (($# >= 2)) && [[ -n $2 ]] || fail "$1 needs a value"
            if [[ $1 == --tls-hostname ]]; then tls_hostname=$2; else tls_credentials=$2; fi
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

check_tls_options() {
    [[ -n ${tls_hostname:-} || -n ${tls_credentials:-} ]] || return 0
    [[ $platform == ubuntu ]] || fail 'TLS installation is supported on Ubuntu only'
    [[ $tls_hostname =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ && $tls_hostname == *.* ]] || fail 'invalid TLS hostname'
    [[ -f $tls_credentials && ! -L $tls_credentials ]] || fail 'TLS requires an existing credentials file'
    [[ $(stat -c '%u:%a' "$tls_credentials") == 0:600 ]] || fail 'credentials must be root-owned mode 0600'
    tls_credentials=$(realpath -- "$tls_credentials")
    python3 "$source_dir/deploy/tls/check-credentials.py" "$tls_credentials"
}

prepare_tls() {
    [[ -n ${tls_hostname:-} ]] || return 0
    apt-get install -y certbot python3-certbot-dns-cloudflare
    certbot certonly --non-interactive --agree-tos --register-unsafely-without-email \
        --dns-cloudflare --dns-cloudflare-credentials "$tls_credentials" \
        --cert-name "$tls_hostname" -d "$tls_hostname" --keep-until-expiring
    python3 - "$source_dir" "/etc/letsencrypt/live/$tls_hostname" <<'CHECK_CERT'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from visualz.server import Server
try:
    generation = Path(sys.argv[2]).resolve(strict=True)
    Server(None)._tls_context(generation / "fullchain.pem", generation / "privkey.pem")
except (OSError, ValueError):
    sys.exit("visualz install: issued TLS certificate or key is unusable")
CHECK_CERT
}

install_tls() {
    [[ -n ${tls_hostname:-} ]] || return 0
    install -d -m 0755 /etc/visualz /etc/letsencrypt/renewal-hooks/deploy
    printf '%s\n' "$tls_hostname" > /etc/visualz/tls-hostname
    chmod 0644 /etc/visualz/tls-hostname
    install -m 0755 "$source_dir/deploy/tls/visualz-deploy" /etc/letsencrypt/renewal-hooks/deploy/visualz
    RENEWED_LINEAGE="/etc/letsencrypt/live/$tls_hostname" /etc/letsencrypt/renewal-hooks/deploy/visualz
    install -d -m 0755 /etc/systemd/system/visualz.service.d
    cat > /etc/systemd/system/visualz.service.d/tls.conf <<'TLS_UNIT'
[Service]
AmbientCapabilities=CAP_NET_BIND_SERVICE
ExecStart=
ExecStart=/usr/bin/python3 -m visualz --data-dir /var/lib/visualz/data --port 3502 --tls-cert /etc/visualz/tls/current/fullchain.pem --tls-key /etc/visualz/tls/current/privkey.pem --tls-port 443
TLS_UNIT
    install -d -m 0755 /usr/local/lib/visualz /usr/local/sbin /etc/systemd/system/certbot.service.d
    install -m 0644 "$source_dir/deploy/tls/check-credentials.py" /usr/local/lib/visualz/check-credentials.py
    install -m 0755 "$source_dir/deploy/tls/visualz-certbot-renew" /usr/local/sbin/visualz-certbot-renew
    printf '%s\n' "$tls_credentials" > /etc/visualz/tls-credentials
    chmod 0600 /etc/visualz/tls-credentials
    cat > /etc/systemd/system/certbot.service.d/visualz.conf <<'RENEW_UNIT'
[Service]
ExecStart=
ExecStart=/usr/local/sbin/visualz-certbot-renew -q
RENEW_UNIT
    systemctl daemon-reload
    systemctl enable --now certbot.timer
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
    install_tls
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
check_tls_options
[[ $platform != pi ]] || python3 "$source_dir/deploy/configure-pi.py" --check /boot/firmware
install_packages
prepare_tls
[[ $platform != pi ]] || configure_pi
install_service
if [[ -n $wifi_ssid ]]; then
    nmcli --ask device wifi connect "$wifi_ssid"
fi
printf 'Installed. Reboot when ready. Control: http://%s.local:3502/control\n' "$(hostname)"
echo 'The stage owns tty1 after reboot. Keep SSH or tty2 available for maintenance.'
