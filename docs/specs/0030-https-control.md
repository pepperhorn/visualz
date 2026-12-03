# 0030 — HTTPS control UI on port 443 with a real certificate

- **Status:** approved (human, 2026-12-03: "dispatch all")
- **Ledger:** 0030 · **Plan:** ../plans/0030-https-control.md (after approval)
- **Author:** lead · **Date:** 2026-12-03

## Problem
The control UI is plain HTTP on a high port (5211, moving to 3502 in 0029). The human wants a clean `https://` address with no port and no browser warnings. HTTPS also makes the page a secure context, which phone browsers require for features such as screen wake lock and camera access.

## Decisions (human, 2026-12-03)
1. **Real certificate, not self-signed.** The hostname is **`videopc.creativeranges.org`**. The certificate comes from Let's Encrypt through the DNS-01 challenge.
2. **DNS is hosted on Cloudflare.** The A record `videopc.creativeranges.org` → 192.168.86.53 (DNS-only, TTL 300) was created by the lead with the `cf` CLI on 2026-12-03. The human keeps the IP stable themselves; no self-updating record. A scoped API token (Zone:DNS:Edit, that zone only) is kept in Infisical and installed on the box. It is never stored in the repo.
3. **Keep plain HTTP as an offline fallback.** At gigs without internet, phones can't resolve the public name. `http://videopc.local:3502/control` and `http://<ip>:3502/control` keep working (0029).

## Goals
- G1. Visualz serves the same app over TLS on **443**, in addition to HTTP on 3502. The service gets only `CAP_NET_BIND_SERVICE` (`AmbientCapabilities`) for this and still runs as `visualz`.
- G2. **Issuing and renewing the certificate uses apt packages:** `certbot` plus `python3-certbot-dns-cloudflare`, with the token in a root-only credentials file.
  - Renewal runs from the existing systemd timer.
  - A deploy hook copies the cert and key to `/etc/visualz/tls/`, owned `root:visualz` with the key at mode 0640, then tells Visualz to reload them (restart or SIGHUP).
- G3. **Installer support:** `deploy/install.sh` takes an optional TLS hostname and credentials path. Without them, behaviour is unchanged (HTTP only). With them, it requests the certificate, installs the hook, and enables 443.
- G4. **Status shows the right links:** the stage status and the control UI list the `https://videopc.creativeranges.org/control` link first when TLS is active. The HTTP fallback links stay listed.
- G5. **Guide:** an "HTTPS" section in `docs/guides/x86-setup.md` covering:
  - the Cloudflare token scope and the DNS record
  - keeping the A record matched to the box's IP (the record is static)
  - checking renewal with `certbot renew --dry-run`
  - what happens offline

## Non-goals
- A self-signed CA, mDNS names on the certificate, or Cloudflare proxying or tunnels.
- Redirecting HTTP to HTTPS. HTTP must keep working offline.
- Authentication on the control UI (separate item).
- The Pi. It can use the same path later, but this item is verified on videopc only.

## Constraints
- **Stack (ADR 0002):** apt packages only. TLS through Python's `ssl` and aiohttp's `TCPSite(..., ssl_context=...)` (`visualz/server/__init__.py:623`).
- **The stage must keep working if TLS fails:** an expired, missing or unreadable cert never stops the stage or the HTTP listener. It's reported in the status instead.
- **Secrets:** the Cloudflare token stays out of git, logs, the backup ZIP and GBrain.
- **Risk:** some routers block DNS answers that point at private IPs (DNS rebinding protection). The guide says how to check: `nslookup videopc.creativeranges.org` from a phone's network.

## Acceptance criteria
- [ ] AC1 — On videopc, `https://videopc.creativeranges.org/control` loads on an iPhone and an Android phone with no certificate warning, and the websocket works over `wss://`.
- [ ] AC2 — `http://videopc.local:3502/control` still works, including with the internet unplugged.
- [ ] AC3 — `certbot renew --dry-run` succeeds, and the deploy hook makes Visualz serve the renewed certificate without a reboot.
- [ ] AC4 — A missing or expired certificate leaves the stage and HTTP running, and the status reports the TLS error (test).
- [ ] AC5 — An install without TLS options behaves exactly as before (test). The service unit has only the one added capability.
- [ ] AC6 — `ruff check . && pytest` pass.

## Dependencies
- 0029 (HTTP port 3502) merges first.

## Open questions
None.
