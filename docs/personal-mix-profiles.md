# Personal mix profiles

Installed on the Pi with the Library-style member screen as **studio-20261031-members-ui** on 31 October 2026. Previous release **studio-20261031-profiles** remains available for rollback.

Studio stores named mixes for each band member independently of sessions and recordings. XR Personal Mix retains its direct connection to the XR18. Studio is optional for normal mixing.

## Use

1. In Studio, open **Room Control → Member profiles**, choose the member, then open **Paired phones → Pair a phone**. The dialog shows a QR code, the copyable Studio address and a six-digit code. The QR and manual code share one use and expire after five minutes. **Generate new code** replaces both.
2. In XR Personal Mix, open **Settings → Studio Engineer integration**, switch it on and choose **Pair with Studio**. Point the camera at the QR code and the app connects automatically. Use **Enter manually** to type a reachable Studio address and the code. If the tablet cannot resolve the Pi hostname, choose an IP address in the Studio dialog. The engineer can pair additional phones or revoke individual pairings. New installations have the integration off. Existing pairings require fresh authenticated contact.
3. Once paired and reachable, **Mixes → Retrieve mix from Studio** appears alongside local mix cards. Use it to browse saved Studio mixes, or choose **Save to Studio…** to save the current setup or upload a local XR18 mix. Uploading a local mix again updates its Studio copy using the same ID; current-mix saves create separate entries. **Refresh mixes** checks for changes; rejected edits are not silently retried. The card disappears after a failed contact check. Switching the integration off stops checks and retains its pairing; Forget pairing removes it. Direct mixer control and local mixes remain independent.
4. **Retrieve to device** creates a new local copy with its full groups, input pictures, Me selections, More Me balance and remembered Off-group gains. Retrieval sends no mixer commands.
5. To recall, select the destination Aux on the phone or in Studio, then **Preview recall → Apply**. Review the current Aux name, mixer identity, input names and before/after levels. Changed names are highlighted; inputs are matched by number. The output master volume is preserved.

Studio can rename members/mixes, delete mixes/profiles and revoke phones. Personal control layouts and More Me are edited in the mobile app. Both apps recall through Studio, which applies the effective send levels and verifies readback. Room Control adopts a neutral baseline for those levels; saved personal control layers are retained separately. A phone initiating recall installs those layers only after its own fresh mixer readback matches. Other controllers adopt the change using their usual external-change behaviour.

When a mix includes output EQ, the Studio recall preview shows its source Aux, mode and bypass state. Recalling to the original Aux includes the EQ when Studio can read the destination’s settings. For another Aux, select **Apply saved EQ** in the preview to include it. A levels-only recall leaves the output EQ as set on the mixer.

Pairing, browsing, uploads, retrieval, service restart and reconnection never recall levels. A failed recall may have changed some sends; the saved profile is retained, unsent writes are discarded and the mixer must be read again. No uncertain recall is automatically repeated. XR18 writes are sequential, so another direct OSC controller can still interfere during recall.

Version 1 supports XR18/XR18V2 mixes and Studio's supported unlinked mono Aux destinations. Cross-mixer recalls are refused. Other mixer models remain available in XR Personal Mix's normal local workflow. Existing Studio saved mixes and local mobile mixes keep their formats and behaviour.

## Persistence and access

Profile JSON and bounded document history live in `personal-mixes/` beside Studio's configured routing backup. They are included in existing verified backups under `.personal-mixes/`; recording restore does not restore or apply them automatically. They can be recovered manually while the service is stopped. No separate profile-restore UI is introduced. The existing backup workflow still requires completed recordings.

Pairing-token hashes and the installation identity live separately in `personal-mix-credentials.json` and are excluded from backups. Restored profiles therefore require new pairing on another installation. Codes and recall previews are memory-only and expire on restart. The Android app remembers its binding in app-private preferences; Android backup remains disabled.

The QR lists the Pi's HTTPS address and up to two alternatives from its certificate. The Android app reads the QR on-device and checks the Studio identity over HTTPS before sending the code. A failed or unconfirmed pairing requires an explicit retry. HTTP-only Studio installations can use manual entry.

The member API scopes a bearer credential to one profile. Bearer credentials are refused on engineer and recorder endpoints. The existing Studio engineer interface still trusts the local network; pairing does not add authentication to that interface or restrict direct XR18 OSC access. Use this feature on the same trusted recording LAN as Studio. The current HTTP installation and direct OSC connection do not provide encrypted transport.

## HTTP contract

All paths are under `/api/personal-mix/v1/`. Mutating requests require JSON and `X-Studio-Client: 1`; existing same-origin browser checks are retained. Errors use Studio's existing `{error, code}` response.

| Endpoint | Behaviour |
| --- | --- |
| `GET capabilities` | Returns version, persistent `studio_id`, supported model and Aux destinations. `output_eq: 1` advertises EQ snapshot support. No token required. |
| `POST manage` | Engineer operations include `list`, `create`, `rename-profile`, `delete-profile`, `pair-code` and `revoke`. `pair-code` returns `code`, `expires_in`, `studio_id` and up to three HTTPS `origins` for the QR. Saved-mix actions also accept a `profile` ID. |
| `POST pair` | `{code, device}` returns `{token, studio_id, profile}`. Pairing attempts are bounded. |
| `POST member` | Requires `Authorization: Bearer …`; derives profile from the token. `get`, `save`, `rename`, `delete`, `preview`, `apply` are supported. |

A profile contains `id`, `name`, `revision`, and `mixes: [{id, name, mix}]`. Mix mutations require the current profile `revision`. `save` supplies a stable mix `id`, `name`, and payload. Conflicts return HTTP 409; refresh before resubmitting an explicit edit.

The v1 payload contains `version: 1`, `source: {name, model}`, `inputNames`, `levels`, `groups: [{id, name, members, icon}]`, `me`, `meGroups`, `inputIcons`, and `controls: {baseLevels, groupGains, groupRestoreGains, balance}`. Input lists contain 17 entries. Membership, Me and icon indices are **zero-based**: indices 0–15 are mono inputs and 16 is the stereo Aux 17/18 strip. Icons use lowercase identifiers. Studio's OSC adapter converts index 0 to channel 01 and index 16 to `/rtn/aux`. Masters, dynamics, routing and console mutes are outside this payload.

Clients with confirmed mixer readback can include `outputEq: {sourceBus, enabled, mode, bands, graphic}`. `sourceBus` is an integer 1–6, `enabled` is a boolean, and `mode` is `PEQ`, `GEQ` or `TEQ`. `bands` contains six `{type, f, g, q}` entries in mixer order, with each `type` one of `LCut`, `LShv`, `PEQ`, `VEQ`, `HShv` and `HCut`. `graphic` contains 31 gains in XR18 frequency order from 20 Hz to 20 kHz. All `f`, `g`, `q` and graphic gain values carry the original normalised OSC readbacks in `[0, 1]`, including the inactive EQ bank. Clients must check `output_eq: 1` before uploading an EQ-bearing mix. Studio preserves a stored snapshot if an older client updates the same mix from the same mixer without the field.

Studio recomputes effective levels from the layers and rejects inconsistent, non-finite, out-of-range or unsupported data. Group Off and individual silence remain independent of More Me. Both centred and active More Me levels must fit the supported range. The shared TSV fixture checks the Kotlin/Python calculations and XR18 send quantisation.

`preview` requires `id`, `revision`, `destination` (string `1`–`6`), and a stable per-client `owner`. It returns a short-lived `token`, input names, before/after levels, destination label and mixer identity. `apply` supplies the same fields and token. Previews are bound to profile, saved mix, destination, owner, console identity/epoch, room revision, names, routing/link guards and current levels. A preview can be applied only once.

For an EQ-bearing mix, `preview` also returns `output_eq: {sourceBus, enabled, mode, available}`. An EQ-aware client sends `apply_eq: true` to restore it. Default to including EQ on a verified original Aux and ask before including it on any other Aux. Omit `apply_eq` or send `false` to apply only the levels. A true request requires the current EQ to match the preview and returns `eq_applied: true` only after the mixer confirms all saved parameters. A partial write prompts a fresh read instead of a retry.

## Verification

In the Recording Studio checkout, run `pytest tests/test_personal_mix.py` for protocol validation, pairing expiry/revocation, restart persistence, profile isolation, backup inclusion, stale previews, destination isolation, preserved masters and partial-write recovery. Existing Room Control tests cover transport/readback and gesture recovery. Mobile `:engine:jvmTest` includes profile round trips, readback-gated layer restoration, no duplicate OSC writes and no automatic retry after an uncertain recall. `StudioFixtureTest` consumes the same `personal-mix-v1.tsv` fixture as Python.

See `verification.md` for the checks actually completed. Simulated checks do not constitute fresh hardware verification.

On 19 November 2026, the Pi installed `studio-20261119-qr-pairing`, rolled back to `studio-20261119-bottom-transport`, and reinstalled the new release. The recorder finished idle with both services active. Served UI assets matched the release, the pairing modules matched the implementation commit, and the saved song library and timing files matched the baseline.

A live HTTPS browser decoded the QR from **Room Control → Room tools → Member profiles → Paired phones** and confirmed the Pi hostname and both certificate-covered Wi-Fi addresses. Copying the address, rejecting the replaced code, accepting the new code once and rejecting its reuse all passed. The temporary test binding was revoked and its member removed. Physical tablet scans on both Wi-Fi networks remain open. [XRSM-51](https://kelvinkroll.atlassian.net/browse/XRSM-51)
