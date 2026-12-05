# x86 show host qualification record: videopc

Spec 0025 AC8. Run by the lead over SSH on 2026-12-03, with the human attaching the display.

## Machine
| Item | Value |
|---|---|
| Model | Dell OptiPlex 7040 SFF, BIOS 1.24.0 (final release), legacy BIOS boot |
| CPU | Intel Core i7-6700 |
| RAM | 8 GB (7.1 GiB usable) |
| OS | Ubuntu 26.04.1 LTS, kernel 7.0.0-44-generic, Python 3.14.4 |
| Boot disk | 128 GB M.2 2230 NVMe, LVM root |
| Recordings | TOSHIBA DT01ACA050 500 GB 7200 rpm, ext4 `VZREC` at `/srv/visualz-recordings` |
| Hostname | `videopc` (mDNS `videopc.local` answers on the LAN); IP from DHCP |
| Visualz | main @ 6f29e30 (with 0029 port 3502, 0030 HTTPS, 0031 display fixes, 0035 fps sampler) |

## Display
| Item | Result |
|---|---|
| GL renderer | Mesa Intel(R) HD Graphics 530 (SKL GT2): hardware, not llvmpipe |
| VA-API | On amd64 the installer keeps an installed iHD driver or installs `intel-media-va-driver`, and installs `vainfo`; check with `vainfo --display drm --device /dev/dri/renderD128` as the `visualz` user. Hardware qualification is pending. |
| Detected profile | `high` |
| Connector | HDMI-A-1 to an "M40" screen |
| Output mode | **1920×1080 progressive @ 60 Hz** (crtc `1920x1080` 148.5 MHz) |
| Vsync | on (0031): 58.9–59.0 fps reported, also after the 0035 sampler fix, so about one vblank a second is missed (S27) |

**EDID override (host-specific).** This screen's EDID lists 1920×1080i as its preferred mode. KMS and SDL pick that mode even with `video=HDMI-A-1:1920x1080@60`, and SDL has no control over interlacing. The fix on this host:
- `/lib/firmware/edid/videopc-hdmi.bin` is the screen's own EDID with base DTD 0 replaced by the CEA 1080p60 timing (`02 3a 80 18 71 38 2d 40 58 2c 45 00`) and the checksum fixed.
- The kernel argument `drm.edid_firmware=HDMI-A-1:edid/videopc-hdmi.bin` is set in `GRUB_CMDLINE_LINUX_DEFAULT`. The original is backed up as `/etc/default/grub.before-visualz`.
- `/etc/initramfs-tools/hooks/visualz-edid` copies the file into the initramfs.

**Remove the kernel argument if a different screen or projector is used.** The override replaces that display's EDID.

## Frame rate per mode at 1920×1080 (AC3: 60 s each, sampled every 2 s from `/api/stage/status`)
| Mode | Min fps | Avg fps |
|---|---|---|
| plasma | 58.8 | 58.9 |
| pixel-eye | 58.1 | 58.8 |
| kaleido | 57.7 | 58.9 |
| prism | 58.1 | 58.9 |
| liquid | 57.9 | 58.9 |
| opart | 58.7 | 59.0 |
| chromascope | 58.1 | 58.9 |
| gallery | 58.1 | 58.9 |
| spectrum-grid | 58.2 | 58.9 |
| oscilloscope | 57.9 | 58.9 |
| star-tunnel | 58.5 | 59.0 |
| ribbons | 58.9 | 59.0 |
| beat-mosaic | 57.7 | 58.8 |

Every mode holds at least 55 fps, so **AC3 passes**. The Visualz process used about 25 % of one CPU while rendering.

## Boot (AC4)
- systemd reports startup finished in 6.6 s (kernel 0.6 s, initrd 2.3 s, userspace 3.7 s).
- The control server is listening 7.6 s after kernel start.
- The stage starts on boot with no keyboard attached.
- **Pending:** the human confirms the BIOS setting AC Recovery = Power On, then a mains pull-and-restore test.

## HTTPS (0030)
- `https://videopc.creativeranges.org/control` serves on 443 with a Let's Encrypt certificate (DNS-01 through Cloudflare); `stage.tls.active` is true.
- The service runs as `visualz` with only `AmbientCapabilities=cap_net_bind_service` added.
- `visualz-certbot-renew --dry-run --run-deploy-hooks` succeeded on 2026-12-03 (AC3). It waits a random delay of up to about 8 minutes when run without a terminal.
- HTTP on 3502 stays up alongside it.
- **Pending:** AC1, a phone test from iPhone and Android; AC2, HTTP with the internet unplugged.

## Devices
| Device | Result |
|---|---|
| OBSBOT Tiny (`6e30:fef0`) | `/dev/video0` and `/dev/video1`, and the UAC microphone "Tiny" |
| Zoom Q2n HD | **Pending:** not connected during this run (AC6) |
| X32 X-USB | ALSA card `XUSB`, 32 channels |
| DMXking USB DMX micro | `/dev/visualz-dmx` → ttyUSB0 (FTDI 0403:6001) |

## Still open
- AC4: power-loss restore, after the BIOS setting is confirmed.
- AC5: recorder takes on internal storage (0025 T2, after 0003).
- AC6: both cameras at once, and switching between them.
- AC2: `tools/smoke.py` on the device (needs the stage stopped).
