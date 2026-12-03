# OptiPlex 7040 setup

This guide takes a Dell OptiPlex 7040 SFF (Core i7, Intel HD 530, 8 GB RAM,
128 GB Toshiba KBG40ZNS128G M.2 2230 NVMe plus a separate SATA recordings
drive) from bare metal to Visualz on the projector. Use Ubuntu Server
24.04 LTS **amd64**, without a desktop. The hostname is `videopc`; the Pi
remains `videopi` and can stay available as a fallback.

These are operator instructions for the chosen target. An agent performing an
installation must first identify dev or prod and follow the shared-env skill.
A live show deployment needs authorization and a passing smoke test. No hardware
qualification is claimed by this guide.

## 1. Prepare the machine and USB installer

1. Back up files on both selected drives before continuing: the storage steps erase
   them. Unplug recording USB drives and other disks you do not intend to erase.
   Keep a local keyboard and monitor available until SSH and the projector work.
2. With power disconnected, fit the NVMe in the M.2 slot using a
   **2230-to-2280 extender or standoff**: the slot is sized for a 2280 card.
   Secure the short card properly. Fit the separate SATA recordings drive: the
   250 GB SSD is recommended on stage because it has no moving parts; the
   500 GB 7200 rpm HDD is the alternative.
3. On another computer, download the Ubuntu Server 24.04 LTS live-server amd64 ISO
   from [Ubuntu's 24.04 release directory](https://releases.ubuntu.com/24.04/).
   Write it to a spare USB stick using your usual image writer (select the ISO,
   select the USB stick, then write). Writing erases the stick; copying the ISO
   as a normal file does not make an installer.
4. Connect Ethernet to a trusted router shared with the control phone. Connect
   the projector to HDMI or DisplayPort before booting. Connect the XR18 USB
   interface and, for camera checks, the OBSBOT Tiny 1080p and Zoom Q2n HD in
   their UVC/webcam modes. Use USB 3 ports where available.

## 2. Set the BIOS

1. Before installing Ubuntu, update the BIOS using the current OptiPlex 7040
   SFF firmware from [Dell Support](https://www.dell.com/support/home/). Identify
   the machine by its service tag, download its BIOS update to a FAT32 USB
   stick, then use F12 → BIOS Flash Update and follow Dell's prompts. See
   [Dell's USB BIOS update instructions](https://www.dell.com/support/kbdoc/en-us/000123870/how-to-flash-the-bios-on-a-dell-desktop-or-notebook-with-a-usb-thumb-drive).
   Keep mains power connected throughout the update.
2. Turn on the Dell and press **F2** at the Dell logo. Set:

   | Menu | Setting |
   | --- | --- |
   | General → Boot Sequence | UEFI; NVMe / Ubuntu first after installation |
   | System Configuration → SATA Operation | AHCI |
   | Power Management → AC Recovery | Power On |
   | Power Management → Deep Sleep Control | Disabled |
   | Power Management → Block Sleep | Enable to block S3 sleep |

   Menu wording may vary by firmware. These settings are described in the
   [Dell 7040 SFF owner's manual](https://dl.dell.com/topicspdf/optiplex-7040-desktop_owners-manual3_en-us.pdf).
3. Apply changes and exit. Press **F12** at the next Dell logo and choose the
   USB stick's **UEFI** boot entry. Choose **Try or Install Ubuntu Server**.

## 3. Install Ubuntu Server on the NVMe

Use the arrow keys, Tab and Enter to move through the text installer. Space
selects a checkbox. Select Done to advance each screen.

1. Choose your language and keyboard layout. Select **Ubuntu Server (minimized)**
   when offered. Configure Ethernet with DHCP; confirm it has an address. Leave
   proxy blank unless your network requires one, and accept a working mirror.
2. On Storage configuration, select **Custom storage layout**, rather than the
   automatic whole-disk/LVM layout. Use plain partitions, without encryption
   that would require a password at each boot.
3. Identify the **128 GB Toshiba KBG40ZNS128G NVMe by model and size**, select
   it and inspect its partitions. If partitions already exist, choose
   **Reformat**, then confirm **Reformat** in the dialog (the other option is
   Cancel). There is no partition-table selector: on this UEFI-booted amd64
   system, the installer uses GPT automatically. On a blank drive, Reformat is
   disabled: skip it. In either case choose **Use As Boot Device**; the installer
   creates the EFI System Partition. Confirm it is FAT32 and mounted at
   `/boot/efi` (keep the proposed size, at least 538 MiB), and that free space
   offers **Add GPT Partition** before continuing.
4. Select NVMe free space → **Add GPT Partition**. Create an ext4 partition
   mounted at `/`, using all remaining space (leave Size blank). The OS uses
   the whole NVMe: EFI plus root. Do not create a recordings partition on it.
5. Leave the second SATA SSD/HDD untouched in the Ubuntu installer. Step 4 below
   prepares that drive separately. Check the storage summary before Done →
   Continue: all planned formatting must be on the 128 GB NVMe. Only then
   confirm the erase. See Ubuntu's [storage configuration reference](https://canonical-subiquity.readthedocs-hosted.com/en/latest/howto/configure-storage.html)
   for the custom layout controls.
6. In Profile setup, choose your own administrator name and password. Set the
   server name to **videopc**. Do not call your login user `visualz`: the Visualz
   installer creates that separate service account. Skip Ubuntu Pro if unused.
7. Select **Install OpenSSH server**. Import your SSH key if available, or keep
   password login available until you have tested key access. Select no featured
   server snaps. Do not install a desktop or display manager.
8. Finish installation, select Reboot Now, and remove the installer USB when
   prompted. Log in with your administrator account. Confirm:

   ```bash
   hostnamectl
   cat /etc/os-release
   dpkg --print-architecture
   test -d /sys/firmware/efi && echo 'UEFI boot confirmed'
   hostname -I
   ```

   Expect `videopc`, Ubuntu 24.04, `amd64` and UEFI. From another computer, test
   `ssh YOUR_LOGIN@IP_ADDRESS` using the login and address you just obtained.
   Keep this connection for maintenance once the stage takes the local console.

## 4. Format and mount the second SATA drive

1. Install the disk tools, then identify both drives by **model and serial**:

   ```bash
   sudo apt-get update &&
   sudo apt-get install -y parted e2fsprogs nano &&
   lsblk -o NAME,MODEL,SERIAL,SIZE &&
   lsblk -o NAME,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINTS &&
   findmnt -no SOURCE / &&
   ls -l /dev/disk/by-id/
   ```

   Every command in these disk steps must succeed before you continue to the
   next step. Stop on any error; do not paste the whole section at once.

   The NVMe holds `/` and `/boot/efi`. Choose the other, SATA drive: either the
   250 GB SSD or 500 GB HDD. Match its serial to the `ata-...` whole-disk entry
   in `/dev/disk/by-id/` (without a `-partN` suffix).
2. **The next formatting commands erase the selected SATA disk and all its
   partitions. Selecting the NVMe or the wrong serial destroys other data.**
   Set this variable to the actual SATA disk entry you identified, replacing
   the example `ata-MODEL_SERIAL` text. Inspect it again before continuing:

   ```bash
   recordings_disk=/dev/disk/by-id/ata-MODEL_SERIAL &&
   readlink -f "$recordings_disk" &&
   lsblk -o NAME,MODEL,SERIAL,SIZE,FSTYPE,MOUNTPOINTS "$recordings_disk"
   ```

   Stop if it resolves to the NVMe, includes `/` or `/boot/efi`, has any mounted
   partitions, or does not match the chosen SATA drive. Unmount any old data
   partitions explicitly, after backing them up. Do not copy a `/dev/sda` name
   from another machine; device letters can change.
3. Replace both example values below with the SATA by-id path and serial you
   just checked. Paste the **entire parenthesised block** together. It runs in
   a subshell that stops on any failed command or check; do not run its lines
   separately. It rechecks the disk before partitioning, then verifies the GPT,
   single partition, parent disk and size before formatting.

   ```bash
   (
       set -euo pipefail
       trap 'echo "Disk setup failed. Stop; do not continue to fstab." >&2' ERR
       recordings_disk=/dev/disk/by-id/ata-MODEL_SERIAL
       expected_serial=SERIAL_FROM_LSBLK
       disk=$(readlink -f "$recordings_disk")
       test -b "$disk"
       disk_type=$(lsblk -dnro TYPE "$disk")
       test "$disk_type" = disk
       transport=$(lsblk -dnro TRAN "$disk")
       test "$transport" = sata
       serial=$(lsblk -dnro SERIAL "$disk")
       test "$serial" = "$expected_serial"
       lsblk -o NAME,MODEL,SERIAL,SIZE,FSTYPE,MOUNTPOINTS "$disk"
       mounts=$(lsblk -nro MOUNTPOINTS "$disk")
       test -z "${mounts//[[:space:]]/}"
       read -r -p 'Erase this SATA disk? Type its serial: ' confirmation
       test "$confirmation" = "$expected_serial"
       sudo parted --script "$disk" mklabel gpt
       sudo parted --script "$disk" mkpart primary ext4 1MiB 100%
       sudo partprobe "$disk"
       sudo udevadm settle
       current_disk=$(readlink -f "$recordings_disk")
       test "$current_disk" = "$disk"
       serial=$(lsblk -dnro SERIAL "$disk")
       test "$serial" = "$expected_serial"
       table=$(lsblk -dnro PTTYPE "$disk")
       test "$table" = gpt
       layout=$(lsblk -nro TYPE "$disk")
       test "$layout" = $'disk\npart'
       partition=$(readlink -f "${recordings_disk}-part1")
       test -b "$partition"
       parent=$(lsblk -dnro PKNAME "$partition")
       test "$parent" = "${disk##*/}"
       disk_bytes=$(lsblk -bdnro SIZE "$disk")
       partition_bytes=$(lsblk -bdnro SIZE "$partition")
       (( disk_bytes > partition_bytes && disk_bytes - partition_bytes <= 2097152 ))
       mounts=$(lsblk -nro MOUNTPOINTS "$disk")
       test -z "${mounts//[[:space:]]/}"
       lsblk -o NAME,MODEL,SERIAL,SIZE,PTTYPE,FSTYPE,MOUNTPOINTS "$disk"
       sudo mkfs.ext4 -L VZREC "$partition"
       filesystem=$(sudo blkid -p -s TYPE -o value "$partition")
       test "$filesystem" = ext4
       label=$(sudo blkid -p -s LABEL -o value "$partition")
       test "$label" = VZREC
       sudo blkid -p -s UUID -o value "$partition"
   )
   ```

   Continue only if the entire block succeeds. On failure, stop and investigate;
   do not take a UUID from an old filesystem. Save the UUID printed after the
   format and label checks. Exactly one filesystem should be labelled VZREC.
   Use either SATA drive, not both with the same label.
4. Create the mount point, back up and edit the filesystem table:

   ```bash
   sudo mkdir -p /srv/visualz-recordings &&
   sudo cp -a /etc/fstab /etc/fstab.before-visualz &&
   sudo nano /etc/fstab
   ```

   Add this line with the UUID you just read. If an entry already uses
   `/srv/visualz-recordings`, replace it rather than creating a duplicate:

   ```text
   UUID=YOUR_RECORDINGS_UUID /srv/visualz-recordings ext4 defaults,nofail 0 2
   ```

   Leave root and EFI entries alone. In nano, Ctrl+O then Enter saves; Ctrl+X exits.
   `nofail` lets the stage boot even if this filesystem is missing. It does not
   allow the recorder to write into an unmounted directory.
5. Validate the table and mount the new filesystem:

   ```bash
   sudo findmnt --verify --verbose &&
   sudo systemctl daemon-reload &&
   sudo mount /srv/visualz-recordings &&
   findmnt --mountpoint /srv/visualz-recordings -o SOURCE,TARGET,FSTYPE,OPTIONS,UUID
   ```

   Resolve errors before proceeding. The source must be the SATA partition's
   UUID, with ext4 and `rw` in the options. Ownership is set after installing
   the service account.

## 5. Enable packages and run the hardware smoke test

1. Install prerequisites and enable Ubuntu's `universe` repository:

   ```bash
   sudo apt-get update
   sudo apt-get install -y software-properties-common
   sudo add-apt-repository -y universe
   sudo apt-get update
   sudo apt-get install -y git curl nano
   git clone https://github.com/pepperhorn/visualz.git
   cd visualz
   ```

   For a qualified release use the revision supplied by the lead. For an existing
   checkout, enter that checkout instead of cloning over it.
2. Reuse the dependency commands from
   [Install on the target, step 2](pi-setup.md#install-on-the-target), but **skip
   its `cd visualz`**: you already entered the checkout above. From that checkout
   root, run:

   ```bash
   test -f tools/smoke.py && sudo python3 tools/smoke.py
   ```

   Run on the local console with the projector attached, before enabling Visualz.
   Require a moving shader and a Mesa Intel HD 530 renderer. `llvmpipe` or `softpipe` is software
   rendering: stop and report the output if either appears. This smoke test uses
   a small internal framebuffer; it does not prove 1080p stage performance.

## 6. Install Visualz and boot to the stage

1. From the checkout used for the smoke test, run the existing installer:

   ```bash
   sudo bash deploy/install.sh
   ```

   It installs apt packages, creates `visualz`, copies code to `/opt/visualz`, and
   enables `visualz.service` for the next boot. Ubuntu uses Python 3.12; do not
   install target dependencies with pip. Keep the existing Ethernet/netplan
   configuration. For Wi-Fi see [Ubuntu Server networking](pi-setup.md#ubuntu-server).
2. Set recordings ownership **only after confirming the real mount is present**:

   ```bash
   mountpoint -q /srv/visualz-recordings &&
   sudo chown visualz:visualz /srv/visualz-recordings &&
   sudo chmod 0750 /srv/visualz-recordings &&
   stat -c '%U:%G %a %n' /srv/visualz-recordings
   ```

   Expect `visualz:visualz 750`. If `mountpoint` fails, return to step 4; do not
   change ownership of the bare directory on root as a substitute.
3. Reboot with `sudo reboot`. The stage owns tty1 through SDL2 KMS/DRM on i915/Mesa.
   Maintain it over SSH or switch to tty2 with Ctrl+Alt+F2. Follow
   [Verify after reboot](pi-setup.md#verify-after-reboot) for service, journal,
   group and audio checks. Confirm `systemctl show visualz.service -p User -p TTYPath`
   reports `visualz` and `/dev/tty1`.
4. Open `http://videopc.local:3502/control` on the phone on the same trusted LAN;
   use `http://IP_ADDRESS:3502/control` if mDNS is unavailable. The UI has no
   authentication. Confirm the Live status reports **high**, and settings use
   automatic hardware profile in System. Set the stage output dimensions to
   1920×1080 for qualification when the projector supports it, then run
   `sudo systemctl restart visualz` over SSH to apply output changes.

## 7. Check DisplayPort or HDMI mode

1. Inspect actual connector names and the advertised modes:

   ```bash
   for status in /sys/class/drm/card*-*/status; do
       printf '%s: ' "$status"
       cat "$status"
   done
   ```

   The projector connector should say `connected`. Names can include `DP-1`,
   `DP-2` or `HDMI-A-1`; use the suffix after `cardN-`, not the whole directory
   name. Read its modes, for example `cat /sys/class/drm/card0-DP-1/modes`.
   Check the projector's information screen for the actual incoming resolution
   and refresh rate; the modes file lists choices, not the active mode.
2. Keep EDID's choice if it is correct. If it picks the wrong mode, edit
   `sudo nano /etc/default/grub`. Append a video argument inside the existing
   quotes of `GRUB_CMDLINE_LINUX_DEFAULT`, preserving all other arguments.
   Example for a connected DP-1 and a projector supporting 1080p60:

   ```text
   GRUB_CMDLINE_LINUX_DEFAULT="video=DP-1:1920x1080@60D"
   ```

   Substitute `HDMI-A-1` for HDMI, or use `1280x720@60D` if that is the supported
   projector mode. Then run `sudo update-grub` and `sudo reboot`. Confirm the
   argument with `cat /proc/cmdline` and recheck the projector's input mode.

## 8. Check both UVC cameras

1. With both cameras connected and in webcam mode, run:

   ```bash
   v4l2-ctl --list-devices
   ls -l /dev/v4l/by-id/
   ```

   Expect separate entries for OBSBOT Tiny and Zoom Q2n. A camera may expose
   several `/dev/video*` nodes; that does not mean several physical cameras.
   Inspect each capture node, substituting the actual node from the list:
   `v4l2-ctl -d /dev/video0 --list-formats-ext`.
2. In a picture set's camera settings, choose each camera by name and use the
   capture button to take a fresh photo. Verify the photo updates from the chosen
   camera, then switch and capture from the other while the stage stays running.
   Visualz uses UVC stills, rather than a continuous video preview. Record any
   USB disconnect or capture errors from `journalctl -k -b` and the service
   journal. Enumeration alone does not qualify capture or simultaneous attachment.

## 9. Recorder configuration — pending T2

**Placeholder owned by task 0025 T2.** The VZREC partition is prepared, but the
current recorder installer accepts USB storage only. Do not pass the internal
mount to it until T2 adds internal filesystem support and UUID pinning. T2 will
fill this section with the install command and internal/USB selection steps.
See [Recording](recording.md) for the existing USB workflow. Recorder performance
qualification waits for T2 and the item 0003 fixes to merge.

## 10. Record hardware qualification

Complete [the shared reboot checklist](pi-setup.md#verify-after-reboot) and commit
results as `docs/guides/x86-qualification.md` through the lead (task 0025 T3).
Record measured results, not just pass/fail:

- OS release, CPU (`lscpu`), RAM (`free -h`), disks (`lsblk -f`), revision installed.
- Smoke output and GL renderer: Mesa Intel HD 530, without software rendering.
- Projector connector, actual output mode, detected high profile, and internal
  render resolution from `curl http://localhost:3502/api/stage/status`.
- At 1920×1080, sample stage status during 60 seconds in **each visual mode**.
  Record fps per mode; each must hold at least 55 fps (60 fps target).
- Time from power-on to visible stage: at most 60 s. After saving settings,
  reboot and verify restore, phone control, XR18 level response and idle animation
  when audio is unplugged. Restart the service and verify recovery as well.
- Verify VZREC is still a real mount after reboot, with the expected UUID,
  `visualz:visualz` owner and 0750 mode.
- After stopping recording and saving state, test a controlled loss/restoration
  of mains power. The BIOS must power on and the stage return without intervention.
- Both named cameras listed at once; fresh still capture from each, switching without
  restarting the stage.
- After T2: a 30-minute XR18 18-track take at its native rate to internal storage,
  then a second to USB 3 storage. Record dropped frames (require zero) and Stop
  finalisation time (within the recorder timeout). X32 qualification follows in
  item 0004. Leave these results pending until actually tested.

For blank output, audio, mDNS, state backup and recovery, use
[State, upgrades and recovery](pi-setup.md#state-upgrades-and-recovery).
Upgrades refuse recorder configuration or another listener on 3502 before making
changes; move the recorder using the recording guide’s rollback and reinstall
steps with its original options plus `--port 5212` (or another free port), or
free the other listener’s port, then retry.

## HTTPS on 443 (optional, videopc)

Use `videopc.creativeranges.org` on the same LAN as the box. Its Cloudflare
A record is DNS-only, currently `192.168.86.53`, TTL 300. Keep that address
reserved in the router and update the record yourself if it changes. There is
no dynamic DNS. DNS-01 issuance needs outbound internet, but no inbound public
ports. Allow TCP 443 and 3502 on the trusted LAN if using a firewall.

The lead must identify dev or prod and follow shared-env before retrieving the
Cloudflare API token. Use a token scoped to Zone:DNS:Edit for
`creativeranges.org` only ([Cloudflare plugin permissions](https://certbot-dns-cloudflare.readthedocs.io/en/stable/)). Never put the token in a shell command, git, chat,
logs or the state backup. Prepare the root-only file on videopc:

```bash
sudo install -d -m 0755 /etc/visualz
sudo test -e /etc/visualz/cloudflare.ini || sudo install -o root -g root -m 0600 /dev/null /etc/visualz/cloudflare.ini
sudo chown root:root /etc/visualz/cloudflare.ini
sudo chmod 0600 /etc/visualz/cloudflare.ini
sudo nano /etc/visualz/cloudflare.ini
```

Enter `dns_cloudflare_api_token = ` followed by the token in the editor; save
and close. Do not display the file. Confirm permissions without its contents:

```bash
sudo stat -c '%U:%G %a %n' /etc/visualz/cloudflare.ini
sudo apt-get update
sudo apt-get install -y certbot python3-certbot-dns-cloudflare
sudo bash deploy/install.sh --tls-hostname videopc.creativeranges.org \
  --tls-credentials /etc/visualz/cloudflare.ini
sudo systemctl restart visualz
```

These commands accept Let's Encrypt's subscriber agreement. Registration omits
email; monitor the renewal timer and TLS status rather than relying on email
expiry notices. The installer validates that the credentials file contains exactly one
`dns_cloudflare_api_token = <value>` line (plus optional `#` comments or blank lines)
before invoking certbot. It obtains and validates the certificate before stopping
or replacing Visualz, and reuses a current certificate. It installs the
renewal hook and a dedicated `visualz-certbot-renew.service` / `.timer`.
Both scheduled and manual renewals use `/usr/local/sbin/visualz-certbot-renew`.
The TLS drop-in, granting only
`CAP_NET_BIND_SERVICE`, is installed last, after the TLS-capable code and
renewal timer are ready. Without TLS options a fresh install stays HTTP-only;
an upgrade without these options preserves an existing TLS drop-in.

Check `nslookup videopc.creativeranges.org` from the phone's network. It must
return the box's current LAN address. If the router filters public names that
resolve to private IPs (DNS rebinding protection), allow this hostname in the
router's DNS settings. Then, on both iPhone and Android, open
`https://videopc.creativeranges.org/control`: require no certificate warning,
live meters, and a working control change. Browser developer tools should show
`wss://videopc.creativeranges.org/ws`. Stage status lists HTTPS first when active:

```bash
curl http://localhost:3502/api/stage/status
sudo systemctl show visualz -p User -p AmbientCapabilities
sudo systemctl status visualz-certbot-renew.timer
sudo /usr/local/sbin/visualz-certbot-renew --dry-run --run-deploy-hooks
```

Use the wrapper for every manual renewal, including after rotating the token.
It rejects malformed replacements before certbot runs, without printing input.
The Visualz timer uses this same wrapper; do not call `certbot renew` directly.
Issuance and renewal use only the fixed `visualz` lineage, with certbot state
in `/etc/visualz/letsencrypt`, work files in `/var/lib/visualz-certbot`, and logs
in `/var/log/visualz-certbot`. The system-wide certbot timer and other lineages
are unchanged. The installer removes its former override of `certbot.service`.
The operator file is checked, then atomically installed as
`/etc/visualz/cloudflare.ini` (root 0600). That is the only credentials path
passed to certbot. Any saved Visualz renewal configuration using another path
is repaired before issuance or renewal, including when a current certificate
is kept. Token rotations must keep this canonical file in the documented format.
TLS publication and timer setup finish before the installer stops Visualz, so
a failure in those steps leaves the running stage and HTTP available.

The last command tests DNS renewal and the deploy hook; [Certbot dry-run hooks](https://eff-certbot.readthedocs.io/en/stable/man/certbot.html) use the
active certificate, not the staging certificate. The hook publishes a complete
cert/key pair at `/etc/visualz/tls/current`, root:visualz, mode 0640, under 0750
directories. The hook serializes publication with `flock` and uses separate
staging paths for overlapping calls. Visualz pins that published generation
for certificate validation and loading; it polls changes every two seconds and replaces the TLS
listener without restarting the stage. Existing HTTP and websocket connections
continue. Old certificate directories are retained for operator rollback.

Unplug internet and verify `http://videopc.local:3502/control` (or the numeric
LAN IP) still works. Public DNS may be unavailable offline; HTTP never redirects.
Missing, unreadable or expired certificates disable HTTPS and appear under
`stage.tls.error`; the stage and HTTP continue. Correct the files and HTTPS
recovers within two seconds. To disable TLS entirely, remove
`/etc/systemd/system/visualz.service.d/tls.conf`, run `sudo systemctl daemon-reload`
and restart Visualz. Keep the credentials root-only for future renewal.
