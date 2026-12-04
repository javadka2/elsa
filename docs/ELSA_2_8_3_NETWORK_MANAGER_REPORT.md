# ELSA 2.8.3 — Network Manager Stage 1 Report

## Source base

Built from the latest complete project archive available in this conversation:
`ELSA-2.8.2-Groq-Stage1.zip` (version 2.8.2). Existing Groq, EDITH hybrid,
file-intelligence, memory, typography, and HUD code was retained. The user's
live Mac folder was not directly accessible; changes are delivered as a new
archive and should be applied only after backing up the local folder.

## Added

- V2Box SIP002 Shadowsocks URI parser for the exported base64-userinfo format.
- macOS Keychain-only credential storage with staged write/read-back verification.
- Project-local Xray installer for macOS arm64, pinned to Xray-core v26.10.21.
- Minimal Xray config: loopback-only SOCKS inbound, one Shadowsocks outbound,
  no direct fallback, no TUN, and physical-interface socket binding.
- `NetworkManager` with sticky active-node behavior, Netherlands/Germany
  preference for initial/failover selection, Groq HTTPS health probes, three
  consecutive failures before failover, and macOS notifications.
- GroqProvider-only SOCKS5H proxy injection. No global proxy environment is set.
- Optional startup integration, disabled by default. If enabled and the local
  proxy cannot start, ELSA fails closed instead of sending Groq traffic directly.
- Setup commands: `--import-clipboard`, `--install-xray`, `--check`, `--probe`.
- Documentation and four focused network regression scripts.

## Security defaults

- `ELSA_NETWORK_ENABLED=false` by default.
- V2Box settings and macOS system routes are never modified.
- Local SOCKS listens only on `127.0.0.1`.
- Credentials go to macOS Keychain; no plaintext config file fallback.
- Xray runtime config uses mode `0600` and is deleted after startup.
- If a physical interface cannot be identified, startup is refused.
- No direct fallback when every Shadowsocks node fails.

## Tests

The complete offline regression runner passed all 16 scripts in the build
container, including the original 12 regression areas and new network tests.
The suite covers URI parsing, Keychain storage abstraction, generated Xray
config safety, sticky selection, three-failure failover, no-direct-fallback,
and Groq-only proxy injection.

## Not yet verified on the user's Mac

- Download/launch of the signed macOS arm64 Xray binary on the target machine.
- Whether the 35 real subscription nodes are reachable and accepted by Xray.
- Whether `sockopt.interface` bypasses the active V2Box Network Extension on this
  specific Mac/V2Box configuration. Hostname resolution still uses macOS system
  DNS and must be checked separately if any node endpoint is a hostname.
- Real Groq response latency and actual macOS notification presentation.

Therefore auto-start remains off. The user must import the nodes, install Xray,
run `--probe` with V2Box OFF and ON, and only then enable
`ELSA_NETWORK_ENABLED=true`.
