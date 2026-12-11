# Song lookup and local HTTPS

Setup → Song lookup accepts an OpenAI **project API key**. Hosted requests use the project's API billing and any credits available to that project. The [local Pi audio-verification fallback](pi-audio-verification.md) does not use the key or API credit.

## First setup

Adding, replacing and removing provider keys requires a local connection. From your computer, open an SSH tunnel using your Pi account:

```powershell
ssh -N -L 127.0.0.1:8081:127.0.0.1:8080 xradmin@192.168.1.63
```

Keep the tunnel running and open `http://127.0.0.1:8081/#/setup?section=openai`. Save the project key and acknowledge API billing. The Pi needs the systemd-delivered `provider-vault-key` credential used by the other provider keys.

After setup, browsers with access to the Studio over trusted HTTPS can check the connection and research songs. A connection test checks model access. Every paid lookup is explicitly requested. Song research has no Studio dollar cap. Provider billing, quotas, and account spending controls apply. Studio keeps usage estimates, job deadlines, request-size limits and duplicate-submission safeguards.

For a key saved by an earlier release, open **Setup → Song lookup → Migrate saved key** and enter the existing passphrase once. Migration rewrites the encrypted key atomically using the Pi vault. If the passphrase is unavailable, use the SSH tunnel to replace it with a project key. Before migrating on a Pi that may need an older release, preserve the original encrypted envelope in owner-only system storage. Older releases need that envelope or fresh key setup.

## Credential handling

- The Pi stores only a versioned encrypted envelope at `<routing_backup parent>/private/openai-key.enc`, normally `/var/lib/xr18-studio/private/openai-key.enc`. It cannot be placed on the recording drive. That file is not in recording exports, JSON song data or recording backups.
- AES-256-GCM uses a random nonce and the existing machine-bound vault key. The passphrase is used only to decrypt a legacy envelope during migration. On Linux the private directory is 0700 and file is 0600, owned by the service account.
- The browser never retrieves a saved API key. Key entry is write-only and clears after submission. It is separate from the general command/draft machinery and is never written to localStorage/sessionStorage. No key suffix is returned in status.
- Migration attempts are limited to five per minute. Direct lookups run one at a time, at most one per ten seconds and twenty per hour. The cloud research controller runs one job at a time.
- OpenAI requests use certificate verification, bounded response sizes and timeouts. Opt-in Debug returns redacted request and response bodies to the requesting browser while the same key is still configured. Headers are excluded. Raw JSON is decoded for credential redaction, including escaped key values. The log is request-local and clears when the dialog closes or Debug is turned off. Responses exceeding 1 MiB are rejected and their debug body is marked truncated.
- The entered title, artist, recording version and editable research prompt are sent. The Responses request sets `store: false`, caps output and web-search calls, and does not attach audio, saved lyrics, takes or the song library. `store: false` does not override OpenAI's account/data-retention policies.

To revoke a key, use the provider console.

## HTTPS on the Pi

The server can serve HTTP and HTTPS through one application/engine owner. On the installed Pi, network access uses HTTPS on port 8443. HTTP on port 8080 is blocked on every non-loopback interface and retained for internal appliance checks and SSH tunnels. Anyone who can reach the Studio over HTTPS can start billable research once keys are configured. Keep the appliance on a trusted private network.

The administrator prepares a dedicated local certificate authority and server certificate on the Pi:

```sh
sudo /opt/xr18-studio/.venv/bin/python deploy/prepare-https.py \
  --hostname xr18-soundengineer.local --ip 192.168.1.63 --ip 192.168.0.163
```

The CA is constrained to the specified studio hostname and IP addresses. Its private key stays root-only under `/etc/xr18-studio/pki`. Only the service's server key is group-readable by `xr18-studio`. Never copy the CA private key to client devices or the recording drive. The preparation script refuses to overwrite existing certificates.

Add these settings under `[studio]` in `/etc/xr18-studio.toml`, while retaining existing values:

```toml
tls_cert = "/etc/xr18-studio/tls/server.crt"
tls_key = "/etc/xr18-studio/tls/server.key"
tls_port = 8443
```

For a deployment that needs rollback to an older release, a systemd drop-in can instead set `XR18_TLS_CERT`, `XR18_TLS_KEY` and `XR18_TLS_PORT`. These are defaults when the TOML fields are absent. Old releases ignore these environment variables, so their HTTP health check continues to work during rollback.

Restart `xr18-web` only when the recorder is idle. Verify HTTP health, trusted HTTPS health, a secure WebSocket and idle transport afterward. TLS certificate load/bind errors fail startup rather than silently claiming that HTTPS is active. Restore the prior configuration/release if verification fails.

Transfer only the public `ca.crt` over the existing trusted SSH connection, verify its SHA-256 fingerprint, and trust it on each device:

- Windows: import it into the current user's Trusted Root Certification Authorities. This trusts certificates only within the CA's name constraints.
- iPhone/iPad: install the certificate profile, then enable full trust for that root in Settings → General → About → Certificate Trust Settings.
- Android: install it as a CA certificate using the device's security/credential settings. Browser and managed-device policies vary.

Do not bypass browser certificate warnings. Verify the certificate and trust setup instead. For other devices, their owner must complete installation. The hostname also needs to resolve to a reachable Pi address; mDNS generally does not cross routers. Use a local DNS/hosts entry when the client and Pi sit on different subnets. The certificate includes configured IPs for an address-based fallback.

The server certificate lasts one year; renew it with the same CA before expiry. Keep the old certificate/key for rollback, generate a replacement server key/CSR with the same SANs, sign it with the protected CA, and restart the web service while idle. The CA lasts ten years. New client trust is required if the CA is replaced. No automatic renewal is installed by this change.

## Sources and review

Song lookup defaults to **GPT-6.1 Terra · Light** (`gpt-6.1-terra`), with **GPT-6.1 Sol** (`gpt-6.1-sol`) and **GPT-6 Astra** (`gpt-6-astra`) selectable in **Setup → Song lookup**. Settings also contains the supported effort levels, Standard/Pro mode and editable prompt. Astra/Sol accept low, medium, high, xhigh and max; Terra additionally accepts none. Pro sends `reasoning.mode: "pro"`; Standard preserves the API default. The prompt is editable up to 16,000 characters, with Reset prompt restoring the original. These preferences are saved in this browser's existing local-storage entry. Debug defaults off and is not persisted. The server allowlists models, efforts and modes and validates preferences before issuing a request. Only lookup accepts a larger, bounded 128 KiB JSON body; credential endpoints retain their 8 KiB limit. Each lookup allows 12,000 output/reasoning tokens, four search tool calls and 180 seconds; rate limits and no-retry behaviour remain. Higher-effort and Pro requests can reach those caps. Unknown values stay null. Original source JSON, links and notes are retained in a draft for explicit review before saving. No recording is analyzed or uploaded; unavailable lyrics use the requested source-link fallback. See [Songs documentation](songs.md).

Official references: [API key handling](https://developers.openai.com/api/docs/guides/api-keys), [Responses web search](https://developers.openai.com/api/docs/guides/tools-web-search), [GPT-6.1 Terra capabilities](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [Light/Low reasoning settings](https://learn.chatgpt.com/docs/models), [ChatGPT sign-in eligibility](https://developers.openai.com/siwc/quickstart).

## Verification

`tests/test_openai_settings.py` exercises encrypted storage, one-time migration, restart, write-only key handling, local key administration, HTTP/origin restrictions, request limits and shared HTTP/HTTPS lifecycle. Cloud worker tests exercise submission above the former Studio cap, usage records and reuse of cached provider receipts. Provider calls use test doubles.

XRSM-58's production build, 146 focused Linux tests, 88 JavaScript tests and the Songs Chromium suite passed. The browser test migrated a fixture key in Setup, confirmed that the passphrase form disappeared, and opened Research song without an unlock. The checks use test keys and mocked providers.

## XRSM-58 Pi rollout on 20 November 2026

The Pi serves `studio-20261120-song-lookup-r2` from `463caeb`, which includes the existing Showtime picker and chord countdown. The guarded updater installed it, rolled back to `studio-20261120-showtime-picker`, and reinstalled it. All 10 served UI files, six web modules and six research-worker modules matched the package. The other 85 release files, saved song library, 836 timing records and encrypted credentials matched their baselines. A root-only copy of the original encrypted key is retained on the Pi for rollback after migration.

Trusted HTTPS Chromium checks at 1440 and 390 px confirmed the migration form and rejection of remote key administration. The Pi's isolated runtime fixture verified migration, key access after restart, research above the former Studio cap and reuse of the cached provider response. The user’s saved key is still in its original encrypted format and needs its existing passphrase once. The web and recorder engine services were active and the transport was idle. The XR18 console was offline during routing verification.

## Installed appliance — 9 November 2026

Before the Songs update, release `studio-20261109-sol-light` was installed; `studio-20261109-https-only` is the immediate rollback release. The earlier HTTPS and Soundcheck layout releases are retained. The latest update changes the lookup model to GPT-6.1 Sol with low reasoning and shows its Light label in Settings. It preserves the encrypted credential file, HTTP network block and audio engine binary. Independent mixer readbacks matched routing and levels before and after the idle updates. The recent Soundcheck layout was preserved: its baseline UI build matched the previous deployed bundle byte for byte before adding the Song lookup tab.

The Pi serves verified HTTPS and WSS on port 8443, with HTTP on 8080 now restricted to loopback. Certificate validation and installed file hashes passed on the recording LAN; plain-LAN HTTP credential rejection was tested before the complete network HTTP block was installed. The local browser showed the first-key setup form through an SSH tunnel without console warnings or errors. No real API key or paid request was used in verification. The complete Linux suite passed 385 tests; the final focused suite passed 10 tests after adding configuration-environment coverage. TypeScript checking and the production UI build passed.

The public CA certificate copied over the existing trusted SSH connection is `artifacts/openai-https/xr18-studio-ca.crt`. Its SHA-256 fingerprint is:

```text
7D:6F:AE:A0:58:0B:5D:69:3E:50:78:CC:3F:C0:E5:39:84:70:1C:3F:3F:78:B5:A8:37:4C:BE:5A:EF:C8:AB:B5
```

Windows current-user trust was installed and confirmed by the user. Other computers/tablets need their own certificate installation. The Pi now advertises its hostname on active Ethernet (`eth0`), replacing an old `wlan0` advertisement that no longer matched the connected interface.

The Archer is `192.168.1.63` on the EE network; the Pi is `192.168.0.163` inside its recording LAN. EE-side HTTPS additionally requires TCP 8443 forwarded on the Archer to `192.168.0.163:8443`. No internet-facing EE forwarding is needed. A direct Pi route was tested from this PC, failed to reach HTTPS and was removed automatically; the existing mixer route was preserved. A backed-up Windows hosts-file update now resolves `xr18-soundengineer.local` to `192.168.1.63` on this PC. See [network access](network-access.md) for this two-network arrangement.

The user saved the Archer forwarding rule. Subsequent checks passed at **https://xr18-soundengineer.local:8443** using the Windows account's normal certificate trust, including HTTPS status and WSS. The browser loaded Setup without a certificate warning and showed the recorder connected. Evidence is in `artifacts/openai-https/client-verification.json`, `pi-verification.json` and the before/after mixer readbacks. The user has now saved a project key; its private directory and encrypted file have modes 0700 and 0600 and belong to `xr18-studio`. The model update preserved that file. No paid lookup has been performed for verification; model-access testing requires an unlocked browser session.

## Plain HTTP network block

At the user's request, `deploy/restrict-http.py` installed the dedicated `inet xr18_local_http` nftables table. It rejects TCP 8080 arriving on any interface other than loopback, for both IPv4 and IPv6, without changing other firewall tables. The HTTP listener may still appear in `ss`; the input firewall prevents network clients reaching it. SSH tunnels terminate through loopback and remain usable for first-key setup.

`xr18-http-local.service` reapplies only this table at startup. A drop-in makes `xr18-web` require that service, so the web service does not start when the protection cannot be loaded. The existing nftables service/configuration is unchanged. Installing the rule required no recording-service restart. The service is enabled; a full Pi reboot was not performed. The Windows HTTP connection check was refused, while verified HTTPS/WSS and the internal HTTP health endpoint continued working.

For inspection, use `sudo nft list table inet xr18_local_http` and `systemctl status xr18-http-local`. After administrative firewall changes, `sudo systemctl reload xr18-http-local` reapplies the rule. Rolling back the Studio application does not remove this protection. The obsolete Archer TCP 8080 forwarding rule can also be removed; leaving it present does not bypass the Pi's input rule. Service lifecycle reference: [systemd.service](https://www.freedesktop.org/software/systemd/man/262/systemd.service.html).


## Songs release installed — 2026-11-10

`studio-20261109-songs-terra` is now live; the immediate rollback is `studio-20261109-sol-light`. Research uses GPT-6.1 Terra with Light reasoning and the supplied JSON-map template in Songs. The new native engine mixes the metronome and prepared offline speech onto USB 17/18. Installation preserved the encrypted key, HTTPS setup and network HTTP block. Offline speech preparation, silent real-device playback, unchanged mixer readbacks and Windows-trusted HTTPS/WSS checks passed. The restarted service requires a fresh browser unlock before a real OpenAI connection test. See [Songs verification and limits](songs.md).


The live connection test passed on 2026-11-10 after the user unlocked the saved key: OpenAI accepted the key and exposed `gpt-6.1-terra` to that project. No key or passphrase was read by the assistant. A paid song research request has not yet been run, so billing and web-search execution remain separate checks.
