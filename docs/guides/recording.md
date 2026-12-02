# USB recording: first hardware test

This procedure is for an operator-approved test on the target. The installer is
separate from `deploy/install.sh`; it does not change the working Visualz unit,
start services, mount/format disks, or delete takes. Off-device checks cannot
qualify ALSA sharing or USB throughput. Keep SSH available throughout.

## Prepare and inspect

Use a complete checkout containing T1's recorder (including `--expected-uuid`),
T2 deployment and T3's built `web/recorder` page. The existing Visualz installation
must already work. This installer copies `visualz/recorder` and `web/recorder`
into `/opt/visualz/visualz/recorder` and `/opt/visualz/web/recorder`, adds a
recorder unit, a dedicated ALSA config and a mount-check helper. It validates
both source trees and rejects missing entry points/assets, symlinks, overlapping
source/destination paths and existing dedicated destinations before changes.
It refuses to replace these paths; roll back first if repeating an install.
Existing Visualz dependencies are reused; no package installation is performed.
The separate source checkout must be readable by `visualz` for preflight.

The base `deploy/install.sh` syncs the entire Python and web trees with deletion.
Running it from a combined T1/T3 checkout already puts both recorder directories
in place, so this first-install-only recorder script will refuse to overwrite
them. If they were pre-populated, stop recording and move only those two
recorder directories aside as backups before running the dedicated installer
from a separate complete checkout. Running the base installer later from a
pre-recorder checkout removes those directories. Keep the combined version for
future base installs; stop the recorder before any code replacement.

Inspect locally on the target:

```bash
arecord -l
findmnt -o TARGET,SOURCE,FSTYPE,UUID,OPTIONS
lsblk -o NAME,TRAN,FSTYPE,UUID,MOUNTPOINTS
```

Identify the real USB stick and the stable ALSA card ID. Do not assume its
card index. The examples below use `hw:XUSB,0`; replace this with the ID from
`arecord -l`. The tested direct X32 profile was **32 channels, 44100 Hz,
S32_LE**. XR18 uses **18 channels**, with the actual console rate explicitly
chosen as **44100 or 48000 Hz**. Both widths support either rate in configuration;
preflight must also negotiate that exact profile on the actual hardware.
No resampling or `plughw` wrapper is used.

Use an already mounted USB filesystem: FAT32 (`vfat`), exFAT, ext4 or XFS.
`--record-dir` must name the **mount point itself**, not a directory on the SD
card or a subdirectory. Its path must be absolute, without symlinks or spaces.
Use a dedicated visible mount under `/mnt` or `/media`. Paths at or below
`/home`, `/root`, `/run/user`, `/tmp` and `/var/tmp` are rejected because the
service sandbox masks them; `ReadWritePaths` cannot make them visible.
The filesystem must have a UUID and be writable by `visualz`. For ext4/XFS,
arrange access on that volume for `visualz`; FAT32/exFAT require mount ownership
options matching `id visualz` (uid/gid and a suitable mask). The installer never
changes ownership or mount options on the stick. Do not run it against a drive
with an active take. No secrets or environment file is needed.

## Install without starting

Save the current Visualz audio device and channel choices from its Settings
page. Stop Visualz manually while probing direct hardware; another process
holding the direct interface makes preflight fail safely. This briefly blanks
the stage, so do it outside a show.

```bash
sudo systemctl stop visualz.service
sudo bash deploy/recorder-install.sh --check --hardware hw:XUSB,0 --channels 32 --rate 44100 --record-dir /mnt/takes
sudo bash deploy/recorder-install.sh --hardware hw:XUSB,0 --channels 32 --rate 44100 --record-dir /mnt/takes
```

Replace `/mnt/takes` with the actual mount point; do not create an empty directory
as a substitute for a mounted stick. Use the same flags on both commands.
`--port` defaults to 5212 and must be an unprivileged port other than 5211.
Preflight checks the mount, USB ancestry, UUID, write access and the exact
full-width S32_LE hardware parameters before installing anything. Missing
hardware/drive, read-only volumes and an SD destination fail without changes.
Stacked mounts at the same path are rejected, even if one is an eligible USB
volume. Preflight compares the opened destination with the selected block device.
An interrupted install can leave some of the dedicated paths below;
use the same rollback rather than attempting an overwrite.

## Prove shared capture before recording

The dedicated file `/etc/alsa/conf.d/99-visualz-recorder.conf` defines
`visualz_capture` as `dsnoop`, bound one-to-one across all 32 or 18 USB channels.
It does not change the default PCM. The shared IPC segment is private to the
`visualz` UID (`0600`, fixed key 5212003), so **both processes must run as
visualz**, on the same host IPC namespace. Do not test one client as root.
The recorder explicitly keeps `PrivateIPC=no` for this reason. Avoid another
ALSA config defining the same PCM name or IPC key.

Run two simultaneous, short readers to `/dev/null` in separate terminals:

```bash
sudo -u visualz arecord -D visualz_capture -c 32 -r 44100 -f S32_LE -t raw -d 10 /dev/null
```

Both must open and complete without device-busy/parameter errors. For XR18,
change both commands to `-c 18` and the console's actual rate. This is a manual
AC3 check; parsing a config off-device does not demonstrate sharing.

Start Visualz, select `visualz_capture` as its audio device in Settings, and
retain the original selected channel indices. Visualz opens the full PCM width
and selects its two analysis channels internally. Confirm live levels and
reactive visuals with a known USB send. It must report the same full channel
count and rate as the recorder. If the PCM is not listed, check `arecord -L` and refresh the device list.
As an alternative, set only the device through the existing API:

```bash
curl -X PATCH -H 'Content-Type: application/json' --data '{"settings":{"audio":{"device":"visualz_capture"}}}' http://localhost:5211/api/state
```

Do not select the direct `hw:` PCM while the recorder is running.

```bash
sudo systemctl start visualz.service
sudo systemctl start visualz-recorder.service
journalctl -u visualz-recorder.service -n 50 --no-pager
```

The recorder runs as `visualz` with audio access, higher CPU priority than the
visuals (`Nice=-5`) and an optional realtime thread priority ceiling of 10.
Its filesystem is read-only except for the selected USB destination; temporary
directories are read-only RAM mounts. It retains no administrative capabilities.
The unit passes `--expected-uuid <UUID>` to both preflight and the recorder app;
T1 checks that identity against the opened USB destination on every take.
Startup preflight also pins the block device's major/minor number, rejects
ambiguous mounts, and checks that the visible directory matches that device.
A USB device renumbered after reboot fails closed: inspect the volume identity
and reinstall the dedicated unit using the rollback procedure before continuing.
The service requires the mount and binds its lifetime to the mount unit.
Neither layer provides an SD fallback. Journal output is managed by the host systemd service.
The web port is available to the trusted local network; no firewall is changed.

## Short take, then full count

Open `http://<target>:5212/` (the installer copies T3's recorder page), or use T1's
API procedure from its return report. Check the recorder's capture dimensions
and mounted drive status first. Use a known signal on USB channels 1 and 3.

1. On X32, select only channels 1 and 3 and 16-bit WAV. The hardware still opens
   all 32 channels. Record about 30 seconds, pause, wait, resume, then stop.
   Check `ch-01.wav` and `ch-03.wav`, their content and alignment, and that
   paused time was excluded. Existing takes must remain untouched.
2. Repeat at 24-bit, then all 32 channels. Watch dropout count, levels, available
   space, elapsed time and Visualz frame rate. FAT32 is supported via T1's WAV
   splitting; a short test does not qualify long-take splitting or drive speed.
3. During a take restart only Visualz. Recording must continue (AC11).
4. With recording stopped, stop the recorder and unmount the stick normally.
   Starting the recorder must fail without creating files on SD. Remount the
   same stick; substituting another UUID must also refuse service startup.
   Do not unplug a drive containing valuable active takes just for this test.
5. Qualify XR18 separately at its full 18 channels and actual rate, starting
   with the same small 16-bit selection. AC10 requires 60 minutes at 18 tracks
   with visuals, then another run with webcam attached, both with zero dropouts.

Record console, card ID, rate, drive filesystem/UUID, selected channels, bit
depth, duration, dropout count and Visualz frame rate for the lead to enter in
the ledger. A Pi 2/3's shared USB 2 bus may not sustain 32 tracks; test fewer
armed channels before relying on the X32 full-count result. Do not format this
existing stick. A powered hub can help if USB devices draw too much current.
Only after the tests, if desired, enable startup explicitly:

```bash
sudo systemctl enable visualz-recorder.service
```

A drive missing at boot leaves the recorder stopped; mount the selected drive
and start the service explicitly. Mount management and auto-record are outside
this installation milestone.

## Roll back

Stop the take cleanly in the recorder page, then stop the recorder service:

```bash
sudo systemctl disable --now visualz-recorder.service
```

While Visualz and its control UI are still running, restore the saved direct
device/channel choices in Settings. Then stop Visualz to close its PCM before
removing the dedicated config:

```bash
sudo systemctl stop visualz.service
sudo rm -f /etc/systemd/system/visualz-recorder.service
sudo rm -f /etc/alsa/conf.d/99-visualz-recorder.conf
sudo rm -f /usr/local/lib/visualz-recorder/recorder-config.py
sudo rmdir /usr/local/lib/visualz-recorder
sudo systemctl daemon-reload
sudo systemctl reset-failed visualz-recorder.service
sudo systemctl start visualz.service
```

The dedicated `/opt/visualz/visualz/recorder` and `/opt/visualz/web/recorder`
directories are inert after removing the service. Move only those directories
aside as backups before repeating installation. Leave the rest of
`/opt/visualz/visualz` and `/opt/visualz/web` in place. Keep the USB volume and
every take.
The original Visualz unit, installer, default ALSA PCM and mount configuration
were never replaced. Confirm the old direct input responds again. For a partial
install, remove only the dedicated paths that were created; a missing unit can
make `disable`/`reset-failed` report that it does not exist.
