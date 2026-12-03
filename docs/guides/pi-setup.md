# Pi setup

Target: Raspberry Pi 2 or 3, Raspberry Pi OS Lite **Bookworm, 32-bit**.
Ubuntu Server 24.04+ on x86-64 is the secondary installation path. Both use
SDL2 KMS/DRM directly on the console, with OpenGL ES 2.0 and no desktop.
Orange Pi/Armbian is not supported yet.

T5 prepares the installer; it does not qualify the hardware. T2 audio/render
workers are still stubs at this task's base. A successful install alone cannot
establish AC17 until the integrated build passes the checks below. No installation
or qualification has been performed on videopi.

## Prepare the hardware

- Use a good power supply and SD card. Resolve undervoltage before testing;
  throttling can hide performance and USB failures. On a Pi, inspect
  `vcgencmd get_throttled` and `journalctl -k -b` for power/USB errors.
- Connect the projector to HDMI before boot. The installer requests
  1280×720 at 60 Hz on HDMI-A-1 with full KMS and reserves 128 MB GPU memory.
  GPU memory is set directly in the main `config.txt`; existing `gpu_mem_256`,
  `gpu_mem_512` and `gpu_mem_1024` overrides are retired and kept in the backup.
  KMS directives use an include.
  It backs up `/boot/firmware/config.txt` and `cmdline.txt` once as
  `*.visualz.bak`, then adds a managed include and kernel video argument.
  [Pi configuration reference](https://www.raspberrypi.com/documentation/computers/config_txt.html).
- Pi 2 needs an OS-supported USB Wi-Fi adapter or Ethernet. Pi 3 has built-in
  Wi-Fi. Set the WLAN country with Raspberry Pi Imager or `sudo raspi-config`
  before joining Wi-Fi. Use a private network shared with the control phone;
  client isolation on guest Wi-Fi prevents control. The UI has no authentication.
- Audio needs a USB class-compliant mic or line-input interface; the Pi has no
  built-in capture input. Connect the XR18 directly by USB, then route the wanted
  mixer buses/channels to USB sends in the mixer. Select its ALSA name and the
  two capture channel indices in Visualz once T2 is integrated. USB audio from
  another multichannel mixer follows the same pattern; its USB routing decides
  what the Pi receives. Keep a stable ALSA name rather than a changing card number.
- Optional webcam: a Linux UVC USB camera, used for stills. A powered USB hub may
  help power stability. Audio, camera and network share the Pi's limited USB bus;
  test them together. Do not connect line-level output directly to a mic-only input.

## Install on the target

Before an agent performs a deployment or handles credentials, identify **dev or
prod** and follow the shared-env skill. Installation on the live show Pi requires
separate authorization and a passing hardware smoke test. The commands here are
for the operator on the chosen target, not instructions to deploy automatically.

1. Flash the OS Lite image; set hostname, SSH access, user and country with
   Imager. Connect Ethernet or preconfigure Wi-Fi in Imager. Obtain this repository
   on the target (for example `git clone https://github.com/pepperhorn/visualz.git`).
2. Install the smoke test dependencies before enabling the app:

   ```bash
   sudo apt-get update
   sudo apt-get install -y python3-pygame python3-opengl python3-numpy python3-alsaaudio libgles2 libegl1 libgl1-mesa-dri v4l-utils
   cd visualz
   sudo python3 tools/smoke.py
   ```

   Run from an unused local console, with the projector attached. Require a moving
   shader, hardware GL renderer (not llvmpipe/softpipe), suitable fps and capture
   devices. A root smoke pass tests the driver; the non-root service check below
   is also required. If this fails, stop and give the output to the lead.
3. From the checkout, install using apt dependencies only:

   ```bash
   sudo bash deploy/install.sh
   # Or join a named network during installation:
   sudo bash deploy/install.sh --wifi-ssid 'Band network'
   ```

   Wi-Fi uses `nmcli --ask`, which prompts for the password without placing it in
   shell history or a script. Do not pass passwords as arguments. Run interactively;
   changing Wi-Fi can disconnect SSH. Existing networking is kept when the option
   is omitted. [NetworkManager command reference](https://networkmanager.dev/docs/api/latest/nmcli).
4. Review the installed configuration, then `sudo reboot`. The installer enables
   the service for boot; it does not start the stage or reboot automatically.
   It stops an existing stage during upgrades. Reboot or explicitly restart it
   when ready. Source files are copied as root-owned files into `/opt/visualz`;
   no pip install, virtualenv, browser, Node or build step is used on the target.
   Pi boot preflight requires the default `cmdline.txt`, no `os_prefix`, disabled
   `upstream_kernel` and no custom includes except the managed `visualz-config.txt`.
   Enabled `upstream_kernel` is refused because it can select `upstream/cmdline.txt`.
   Non-default `cmdline=` values and custom includes are refused even under board
   filters; the installer
   does not guess which firmware filters apply. Review and consolidate a custom
   boot setup before installation. This check runs before apt or boot changes.
   To check without installing, run `python3 deploy/configure-pi.py --check /boot/firmware`.

   Existing install roots or managed directories that are symlinks or other file
   types are refused before package installation or service changes. Use real
   directories at `/opt/visualz` and its `visualz`, `web`, and `tools` children.

## Ubuntu Server

For the OptiPlex 7040 show machine (`videopc`), follow the step-by-step
[x86 setup guide](x86-setup.md), including BIOS, Ubuntu installation, recordings
partitioning and hardware qualification.

Use x86-64 Ubuntu Server 24.04+ with a Mesa-supported GPU. Run the same smoke test
and installer. Pi boot files are never edited on Ubuntu. Enable the `universe`
repository if apt cannot find the Python packages. Do not run a desktop display
manager alongside the KMS stage. The service takes tty1; maintain it through SSH
or tty2. The app uses its saved stage resolution or hardware-profile default.
Check the physical connector mode during qualification. If EDID chooses a
different physical mode, add
`video=HDMI-A-1:1280x720@60D` for the actual connector to `GRUB_CMDLINE_LINUX_DEFAULT`
in `/etc/default/grub`, run `sudo update-grub` and reboot.

Ethernet or existing netplan configuration works unchanged. `--wifi-ssid` requires
an already active NetworkManager managing the wireless device. Ubuntu Server often
uses systemd-networkd: configure Wi-Fi with netplan beforehand, or deliberately
migrate the wireless interface to NetworkManager locally. The installer does not
replace the network renderer or disrupt networkd to enable that option.

## Verify after reboot

```bash
systemctl status visualz.service
journalctl -u visualz.service -b --no-pager
id visualz
arecord -l
arecord -L
v4l2-ctl --list-devices
curl http://localhost:3502/api/stage/status
```

The service runs as `visualz`, in the `video`, `render`, `audio`, and `input`
groups, with tty1 attached and automatic restart even on a clean exit. A crash
retries after three seconds. It does not wait for an Internet connection.
Avahi advertises the existing hostname; use
`http://<hostname>.local:3502/control` or the machine's IP address. The integrated
overlay displays the address for the first 20 seconds after startup.

For the hardware gate, record: OS/board, GL renderer, HDMI mode, boot-to-stage time
(target about a minute), fps, audio device/channel mapping and live level response,
phone control, unplugged-audio idle animation, webcam capture if fitted, and a
reboot that restores saved settings. Stop/start via `sudo systemctl restart visualz`
and verify that the stage and control server return. Confirm non-root access in
the journal; a root smoke pass does not prove service DRM-master or VT access.
AC17 requires the reboot and actual audio-capture checks; these remain unverified
off-device.

## State, upgrades and recovery

Persistent state and uploads are in `/var/lib/visualz/data`. Stop the service before
backing up or restoring that whole directory; preserve ownership with `sudo cp -a`.
The installer never copies a checkout's `data/` or changes this directory. Update
from a separate checkout and rerun the installer; it replaces `/opt/visualz` code
and enables the service, leaving state intact. A restart or reboot is required.
Before making changes, the installer refuses an existing recorder configured on
3502 or another process listening there; follow the recorder rollback guide and
reinstall it with its original options plus `--port 5212` (or another free port),
or free the port occupied by the other process, then retry.

- Blank HDMI or DRM permission error: inspect `journalctl -u visualz -b` and
  `journalctl -k -b`. Ensure the screen is connected, tty1 is active, the service
  user has the four groups, and no desktop or another KMS process owns the GPU.
  Use SSH/tty2 for maintenance. On Ubuntu check `/sys/class/drm/*/status` for the
  connector name before changing GRUB. Do not solve permissions by running the
  service as root; report failures for hardware qualification.
- No level: inspect `arecord -l`, mixer USB send routing and chosen capture channels.
  A device appearing in the list does not prove it supplies audio. Use headphones
  and mixer meters to verify the feed before adjusting sensitivity.
- No `.local` URL: use `hostname -I`, check `avahi-daemon` and network isolation.
  If UFW is active, allow TCP 3502 only from the trusted control subnet; the
  installer does not change firewall policy.
- Disable the show: `sudo systemctl disable --now visualz.service`, then
  `sudo systemctl start getty@tty1.service` to restore the console login.
- Roll back Pi boot settings: disable the service, restore both `.visualz.bak`
  files to their original names, remove `visualz-config.txt`, and reboot. The
  backups are from the first install, so review any later manual changes first.
