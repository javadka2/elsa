# ELSA 2.8.3 — Network Manager Stage 1

## Scope

This stage adds an optional, app-scoped Xray transport for Groq requests. It is
**disabled by default** (`ELSA_NETWORK_ENABLED=false`). It does not install a
system VPN, create a TUN interface, edit macOS routes, modify V2Box settings,
or set global `HTTP_PROXY`/`HTTPS_PROXY` variables.

Only the `GroqProvider` HTTP client receives the local SOCKS5H proxy. Browser,
YouTube, Finder, and other applications continue using the network settings
chosen by the user.

## Architecture

- V2Box remains the source of the user's 35 Shadowsocks nodes.
- `setup_network.py --import-clipboard` reads V2Box **Export → Copy Configs**
  from the macOS clipboard and stores parsed credentials in macOS Keychain.
- No URI, password, host, or port is written into the project tree or printed.
- A project-local Xray binary listens only on `127.0.0.1:10980`.
- Xray has exactly one Shadowsocks outbound at a time and no direct fallback.
- The outbound socket is bound to a detected physical Wi-Fi/Ethernet interface
  using Xray `streamSettings.sockopt.interface` (documented for macOS). The
  server hostname, if a URI uses one, is still resolved through macOS's system
  DNS resolver; this DNS path must be checked during the V2Box ON/OFF test.
- Groq requests use `socks5h://127.0.0.1:10980`; all other HTTP clients are
  unchanged.

## Server policy

1. If a previously selected node is still healthy, keep it. Do not scan for a
   faster node while it works.
2. On first selection or after a real failure, test Netherlands/Germany nodes
   and choose the lowest measured HTTPS latency to `https://api.groq.com/`.
3. If none of those work, try the remaining nodes in subscription order until
   one works.
4. A periodic HEAD request is sent through the local proxy. Any HTTP response
   proves the TCP/TLS route reached Groq; no chat completion or model tokens are
   sent.
5. Three consecutive failed probes trigger failover.
6. If every node fails, ELSA reports the outage and does not fall back to the
   Mac's direct route. It retries later. It never changes V2Box's selected node.
7. It does not automatically return to a previously failed node when that node
   becomes healthy again.

## Isolation and security boundaries

- The local SOCKS listener is loopback-only; LAN access is not enabled.
- Xray runs as the current user; no `sudo`, route changes, or TUN permissions
  are used.
- Runtime Xray config is written to a temporary file with mode `0600` and
  removed after Xray has loaded it.
- Server credentials are stored in macOS Keychain. There is no plaintext file
  fallback.
- The state file stores only the active node ID/name and timestamp, not
  credentials.
- The Xray binary is installed under `ELSA/.tools/xray/`, not system-wide.
- If the physical interface cannot be identified, the manager refuses to start
  rather than silently using the default/V2Box route.
- `ELSA_NETWORK_ENABLED` remains false until the user completes the route
  isolation test. Running Xray separately and binding its socket to `en0` is a
  strong isolation measure, but the final behavior must still be verified on
  the target Mac because V2Box's Network Extension and DNS behavior vary by
  configuration.

## Setup on the Mac

From the `ELSA` directory, after V2Box **Export → Copy Configs**:

```bash
./.venv/bin/python setup_network.py --import-clipboard
./.venv/bin/python setup_network.py --install-xray
./.venv/bin/python setup_network.py --check
```

Then run a one-time connectivity test (this starts and stops Xray, but does not
turn on auto-start):

```bash
./.venv/bin/python setup_network.py --probe
```

Repeat `--probe` once with V2Box disconnected and once with V2Box connected.
Check that ELSA can reach Groq in both cases. Do not enable auto-start until
both tests pass.

Only after the isolation test passes, set this in `ELSA/.env`:

```dotenv
ELSA_NETWORK_ENABLED=true
```

Then launch ELSA normally. If the manager cannot establish its private route,
ELSA startup fails closed; it does not send Groq traffic over the default route.

## Updating the V2Box node list

When the subscription changes, use V2Box **Export → Copy Configs** again and
rerun `setup_network.py --import-clipboard`. The previous Keychain list is
replaced only after the new list parses and Keychain write-back verification
succeeds.

## Pinned Xray binary

The installer targets Xray-core `v26.10.21` for macOS arm64 and verifies the
archive SHA-256 before extracting the executable. It does not install or update
Xray automatically at ELSA startup. The version is deliberately pinned for
reproducibility; update it only after a deliberate version review.

## Current limitations

- V2Box subscription refresh is manual; ELSA does not fetch the subscription URL.
- This stage has a local setup/diagnostic CLI and macOS notifications; a full
  Network status panel in the HUD is a later UI task.
- Actual route independence, server availability, and Groq authentication must
  be tested on the user's Mac. The offline regression suite cannot prove those
  live network properties.
