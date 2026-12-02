#!/bin/bash
set -euo pipefail
fail() { echo "recorder install: $*" >&2; exit 1; }
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
if [[ ${1:-} == --help || $# == 0 ]]; then
    echo 'Usage: sudo bash deploy/recorder-install.sh [--check] --hardware hw:CARD,0 --channels 32 --rate 44100 --record-dir /mnt/takes [--port 5212]'
    echo 'Requires an existing Visualz install and mounted writable USB filesystem. Does not start services.'
    exit 0
fi
check=false
if [[ $1 == --check ]]; then check=true; shift; fi
[[ $EUID == 0 ]] || fail 'run on the target as root'
id visualz >/dev/null 2>&1 || fail 'install Visualz first (visualz user missing)'
[[ -d /run/systemd/system ]] || fail 'systemd must be running'
[[ -f /usr/share/alsa/alsa.conf ]] || fail 'install ALSA first'
# shellcheck source=/dev/null
source "$source_dir/deploy/alsa/install-paths.sh"
check_recorder_paths "$source_dir" /opt/visualz
for target in /etc/alsa/conf.d/99-visualz-recorder.conf /etc/systemd/system/visualz-recorder.service /usr/local/lib/visualz-recorder; do
    [[ ! -e $target && ! -L $target ]] || fail "refusing to replace $target; follow rollback guide first"
done
# Accept only installer options before invoking the helper.
args=("$@")
for ((i=0; i<${#args[@]}; i+=2)); do
    ((i+1 < ${#args[@]})) || fail 'each option needs a value'
    case ${args[i]} in
        --hardware|--channels|--rate|--record-dir|--port) ;;
        *) fail 'unknown installer option' ;;
    esac
done
# Check permissions as the recording user and negotiate exact native parameters.
check_recorder_cli "$source_dir" runuser -u visualz --
runuser -u visualz -- python3 "$source_dir/deploy/alsa/recorder-config.py" "$@" --probe
$check && exit 0
staging=$(mktemp -d)
trap 'rm -rf -- "$staging"' EXIT
python3 "$source_dir/deploy/alsa/recorder-config.py" "$@" --render "$staging"
systemd-analyze verify "$staging/visualz-recorder.service"
install -d -m 0755 /etc/alsa/conf.d /usr/local/lib/visualz-recorder
install -m 0644 "$source_dir/deploy/alsa/recorder-config.py" /usr/local/lib/visualz-recorder/
install_recorder_trees "$source_dir" /opt/visualz
install -m 0644 "$staging/visualz_capture.conf" /etc/alsa/conf.d/99-visualz-recorder.conf
install -m 0644 "$staging/visualz-recorder.service" /etc/systemd/system/visualz-recorder.service
systemctl daemon-reload
echo 'Installed, not enabled or started. Follow docs/guides/recording.md to test shared capture and switch the visuals.'
