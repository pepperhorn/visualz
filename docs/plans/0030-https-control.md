# Plan 0030 — HTTPS control UI on 443

- **Spec:** ../specs/0030-https-control.md
- **Verification:** `.venv/bin/ruff check . && .venv/bin/pytest`, plus the on-device check (AC1–AC3) by the lead

## Tasks

### T1 — TLS listener, certbot integration, installer and guide
- **Depends on:** 0029 merged (it owns the same files: `visualz/server/__init__.py`, `deploy/install.sh`, `deploy/visualz.service`, `docs/guides/x86-setup.md`)
- **Route:** implement (default)
- **Owns:**
  - `visualz/server/__init__.py`: the optional TLS `TCPSite` on 443 with an `ssl.SSLContext`, cert reload, and TLS status and links
  - `visualz/__main__.py`: the `--tls-cert`, `--tls-key` and `--tls-port` flags
  - `deploy/install.sh`, `deploy/visualz.service`: `AmbientCapabilities=CAP_NET_BIND_SERVICE` only when TLS is enabled, or always (justify the choice)
  - new `deploy/tls/` (the certbot deploy hook and helper)
  - tests (unique basenames)
  - `docs/guides/x86-setup.md` (HTTPS section)
- **Acceptance:** spec AC4–AC6 in tests. The installer path for AC1–AC3 is documented step by step for the lead to run on videopc.
- **Notes:**
  - certbot: apt `certbot python3-certbot-dns-cloudflare`, with `--dns-cloudflare-credentials /etc/visualz/cloudflare.ini` (root 0600).
  - The deploy hook copies `fullchain.pem` and `privkey.pem` to `/etc/visualz/tls/` (root:visualz, key 0640) and signals Visualz.
  - The installer never prompts for or prints the token. It takes a path to an existing credentials file.
  - The HTTP listener on 3502 is unchanged and starts even if TLS fails.
