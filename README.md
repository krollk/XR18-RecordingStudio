# XR18 Studio

Source repository: [krollk/XR18-RecordingStudio](https://github.com/krollk/XR18-RecordingStudio) (private).

Pi hostname: **`xr18-soundengineer.local`**. Use this for deployment and hardware checks; see [network access](docs/network-access.md) for connection details.

A headless multitrack recorder for Raspberry Pi 4 and the Behringer XR18. Operate it from a browser on your local network. Recording runs independently of browser connections.

**13 December 2026** · The [live control and recording safeguards](docs/xrsm-106-110-live-safeguards.md) are installed on the project Pi. The earlier [hardware verification](docs/verification.md) predates this release. Complete the [rig qualification](docs/xrsm-105/qualification.md) before relying on a single recorder or control path for an important show.

## Recording

1. Open **Library**, choose a session or **New session**, then open **Record** and check the selected inputs and their automatically imported names.
2. Choose **Arm new** for a numbered take or select an existing take and choose **Replace take**. With the mixer connected, Arm can change the audible routing. Review any custom patch changes on the intended XR18 and confirm only if safe.
3. Check the displayed destination and input meters. Arming prepares monitoring. Start begins writing the recording.
4. Press **Start** (or **Start overwrite**). Press **Stop** to save and disarm.

Arming freezes the destination and input selection. **Disarm** cancels preparation. All connected browsers share one transport. Reopening a browser reads the transport. Restarting Studio can interrupt a take. If writer status is uncertain, leave the drive attached and use **Retry Stop**. Check **Library → Trash & recovery** for interrupted audio or a choice between saved versions.

## Input gain and phantom power

Each input now has its own Mic Gain/USB Trim control in Record and Room Control,
plus Soundcheck's Input gain & 48 V section. The active source selects the inline
slider; **Both gains…** opens both independent sliders for that input. Values are
read from the console at startup. Phantom changes require confirmation naming
the physical input. See [the installed release and verification](docs/input-gain-controls-2026-11-03.md).

## React interface and virtual soundcheck

Afterhours is the default studio appearance. To use Daylight Console, use the appearance button in the desktop header, the phone’s screen menu, or **Setup → Appearance**. Each browser remembers its own choice. [Theme design, code review and verification](docs/design/studio-themes/production.md)

On a tablet, open **Setup → Layout → Desktop** to keep the PC navigation and bottom transport. Workspace panels still adapt to the available space. The choice is saved in that browser. Choose **Automatic** to return to the screen menu on smaller displays.

The [studio improvements release](docs/improvements-release.md) adds section pads and shortcuts, waveform zoom and draggable boundaries, optional transition fades, live microphones during soundcheck, recording health, Library search/playlists, Trash/recovery, and local appliance update/rollback controls.

The application has Record, Soundcheck, Room Control, Library, Shows, Songs and Setup workspaces. **Room Control → Export Main LR** replaces the separate Mix & Export workspace. The transport and Return Live control stay visible while navigating. React/TypeScript assets are built with `npm ci && npm run build` in `frontend/` and served locally by aiohttp; no Node server or internet connection is needed on the Pi. Builds must be made before packaging/installing the Python application. The [workflow release](docs/workflow-release.md) documents section dialogs, revision-protected undo, show checklists and opt-in verified backups.

For offline recording on a Pi without a battery-backed clock, open **Setup → System & recovery → Date & time** after each power-on. Check your phone/tablet's date and time, then choose **Set time from this device** and confirm. The device only needs a connection to the recording LAN; internet access is not required. Stop/disarm transport and Return Live first. The app also blocks clock changes during rendering, downloads and backups. This sets the Pi's system clock for subsequent recordings, leaves existing recording timestamps unchanged, and keeps automatic network time synchronization enabled. The displayed time uses the Pi's configured time zone (Europe/London on this rig). It does not preserve time while the Pi is powered off; a battery-backed RTC is needed for that.

Room Control provides console Main/Aux control with independent input/group levels, Off/restore, instrument pictures and previewed saved mixes. Switching screens does not recall console levels. The [original Mixer Desk release](docs/mixer-room-release.md) describes the retired software-mix workflow; its saved data and compatibility APIs remain readable.

[Personal mix profiles](docs/personal-mix-profiles.md) add engineer-paired XR Personal Mix phones, full member-owned personal setups, and previewed recalls from either app to a chosen mono Aux. The current Aux master is preserved. Pairing and saving do not apply mixer settings; normal mobile mixing keeps its direct XR18 connection.

In Library, select a take and choose **Open in Soundcheck**. The first waveform load scans the take in a separate low-priority native process and caches compact per-input peaks in its audio generation. This work is blocked while recording; existing cached peaks can be read without scanning audio. **Start soundcheck** sends original tracks at unity gain to their corresponding USB outputs. Unrecorded outputs are silent. Stereo export controls do not affect these returns.

Soundcheck shows **Sections** alongside the **Timeline**, with a shared playhead across all tracks. Click a waveform to move the playhead, or drag to select a range. For more control, position the playhead and use **Set start here** and **Set end here**. **Save as section** opens a dialog with those times already filled in. **Review sources** shows which inputs play from the recording and which stay live.

Use **Add section** or the **Edit** button next to a section to set its name and times. End must be at least 0.05 seconds after Start and within the take. Sections can be edited while playing, paused or stopped. Saving does not change the running loop; use **Jump** to apply the new range. Undo, Redo and History are in the Sections panel. Markers and notes belong to the audio generation, so an overwrite starts a new set; folder renames retain them.

Choose **Trim take** in Soundcheck, then drag across a waveform or set **Keep from** and **Keep through** to remove the beginning and end. **Preview kept range** plays that range through Soundcheck. Stop playback and choose **Save as edited take** to create shorter WAVs for every track in a new numbered take. To remove a passage in the middle, choose **Cut a selected range**, or open a section's **Edit → Cut this audio**. Open the edited take to audition the join. Section times are adjusted to the shorter audio, and the original take stays available.

**Jump** moves to the start of a section and leaves playback running or paused as it was. Turn on **Repeat section** to loop the selected range. Repeats run in the audio engine and continue without a browser. Optional boundary fades are under **Advanced**; they default to off and never modify saved audio. Loop and seek commands use the existing WebSocket connection; unanswered commands time out and are never automatically replayed. For a Pi connected to two networks, configure hostname discovery on the recording LAN using `deploy/configure-hostname.py` as described below.

Entering soundcheck saves live routing durably in the service state directory. **Return Live** stops playback, restores and verifies saved input routing, and leaves USB sends and all EQ/dynamics/mix settings unchanged. The backup survives service restarts and is retained on verification failure. Stop alone leaves the console in soundcheck routing. If the console was already in playback routing before this release, the existing original-routing backup is used when valid; otherwise configure live inputs in X AIR before entering soundcheck. Arming applies the standard recording routing and ends soundcheck.

Additional commands: `POST /api/return-live`, `/api/waveform` with session/take, `/api/annotations` with session/take/generation/annotations, and `/api/loop` with enabled/start/end. Play accepts seconds and a loop object. Marker positions and loop bounds are validated against the committed take length.

The browser remembers the selected session/take, selected input channels, input names and playback mode across refreshes and reconnections. Preferences belong to that browser and app URL; using a different hostname/IP or clearing browser storage starts a separate set. An active armed/recording destination and its frozen input selection always take precedence. Missing/deleted takes are cleared after a successful library refresh. Selecting a new session name is remembered even before Start creates its folder. Restoring preferences never starts recording or playback.

**Console connection** shows XR18 connectivity separately from **App connected**, which describes the browser-to-Pi connection. While idle, failed console reads trigger bounded read-only discovery on the Pi's attached IPv4 networks, with retries and backoff up to 30 seconds. **Find / reconnect XR18** retries immediately; **Connect to address** supplies an address hint. The last verified discovered address is saved on the Pi. Discovery filters by the saved console identity and refuses ambiguous matches. Original routing backups remain tied to the console identity even if its address changes. Discovery and reconnection do not write routing; Arm and Play still require a complete verified routing transaction. An uncertain routing write/rollback failure is never automatically replayed on another address.

Recordings are stored as mono 24-bit RF64/WAV files. Capture opens all 18 XR18 USB channels; only selected channels are saved. The application supports 48 kHz (default) and 44.1 kHz. The ALSA hardware device must support the configured rate, 18 channels, and S32_LE or packed S24_3LE. There is no capture resampling. Confirm the XR18 clock/sample rate in X AIR before recording or playing a take recorded at another rate.

```text
/mnt/xr18/recordings/
  Friday rehearsal/
    take-0001/
      take.json                  # committed generation, channels, rate, frames
      gen-<unique-id>/
        attempt.json             # attempt state and any error
        input1-pav_vocals.wav
        input2-kelvin_vocal.wav
        ...
        mix.json                 # optional saved mix
        preview.json             # optional current preview metadata
        renders/
          mix.wav
          preview.mp3
    take-0002/
```

For overwrite, Start creates a separate generation inside the selected take. A successful Stop verifies matching track lengths, syncs audio, and atomically replaces `take.json`. Only then is old audio removed. Downloads pin their source generation until complete. Failed or interrupted attempts are retained and marked incomplete; they never replace the previously committed take. There is no automatic promotion of partial recordings. Library → Trash & recovery can inspect an incomplete attempt and copy recoverable aligned audio into a new take, preserving the original. Unusable headers remain available for manual recovery. Header checkpoints improve recoverability, but sudden power loss and filesystem/device caches can still lose audio.

Choose **Browse sessions & takes** to open the recording browser. Session folders appear on the left; the take table shows recording dates, durations, track counts and saved/incomplete status. Select a take to see its input names, then **Load take** (or double-click it). **Use this session** selects a destination for Arm new. **New session** chooses a name without creating folders; Start still creates the destination.

**Delete take** and **Delete session** now move the selected folder, including all audio and incomplete attempts, to Trash after confirmation. Use **Library → Trash & recovery** to restore it. Restore refuses an existing destination. **Delete permanently** in Trash requires a separate fresh confirmation and frees the occupied drive space. The server rejects folders changed since confirmation and blocks deletion while armed, recording, playing, rendering or downloading from the affected folder. Deleting a loaded take clears playback and mix controls in connected browsers. Take numbering is preserved. Interrupted permanent cleanup is hidden from the library and retried at service startup.

**Rename session** and **Rename take** move the actual folders, including all audio generations, previews and incomplete attempts. Names also change on the Windows share. Renaming requires an idle, unarmed transport, no running/queued preview, and no active download from that folder. Existing names cannot be replaced, including names differing only in letter case. A hidden session sequence file preserves take numbering when numbered take folders are renamed. The API resolves each manifest against its current folder; the session/take fields inside existing on-disk generation metadata describe the original recording location. Downloaded archives contain the current names. Use the app for renaming so connected browsers and the loaded take follow the move.

New recordings use `input<number>-<input_name>.wav`, with lowercase names, underscores in place of spaces/punctuation, and accents transliterated to ASCII where possible. For example, input 1 named **Pav Vocals** produces `input1-pav_vocals.wav`. Names are frozen when armed. Existing `ch-01.wav` recordings remain readable and retain their filenames; changing the mixer's labels later does not rename saved audio.

At 48 kHz, 18 channels of 24-bit PCM use approximately **9.33 GB per hour**, calculated as `48000 × 18 × 3 × 3600` bytes, excluding metadata and previews. Start requires the configured reserve plus ten minutes of selected-channel audio. This is a minimum starting allowance, not a recording duration limit or reservation for an entire show. Recording stops incomplete if storage reaches the reserve, disk writes fail, the bounded audio queue fills, an ALSA overrun occurs, or USB disconnects. Existing audio is never counted as reclaimable space during an overwrite.

## Playback and Main LR export

Choose a take and passage in **Soundcheck**, then open **Room Control → Export Main LR**. Check the displayed section and choose **Replay & export selected section**. This stops the current loop, replays that section once through the console and speakers, captures its actual post-fader Main LR return, then stops. It includes the console's processing/effects, current master level and any live microphones. Room adjustments made during the pass are recorded. Cancel is available in the panel and persistent transport.

The capture temporarily uses USB sends 17/18, with a durable backup and verified restoration. It does not change speaker routing or console levels. The physical Main output must already use Main LR. WAV is unnormalised stereo 24-bit RF64 at the take's sample rate; MP3 is encoded from that capture. Downloads and browser listening are available in the same panel. Exports belong to the take generation and are removed with its audio on a successful overwrite; download files you want to retain. Use **Return Live** to finish Soundcheck or recover an interrupted routing change. An unfinished capture is never published as a download.

**Setup → Console & audio → Check USB audio** runs a short signal comparison through the XR18 using the normal playback engine and USB returns 17–18. Stop/disarm and Return Live first. The check temporarily reserves the Aux 17/18 input, keeps it out of the listening mixes, and restores and verifies its controls and USB recording sends afterward. Direct output/monitor routes and other inputs using USB returns must be cleared before it can run. A failed comparison recommends power-cycling the XR18 and checking again; it never reboots the mixer automatically. A routing-recovery failure retains a durable backup and blocks transport until Return Live succeeds. Demo mode never reports a hardware pass. A pass describes the short test, not continuous monitoring or a guarantee against a later USB fault.

Room Control input faders show their **effective levels**, matching XR Personal Mix: moving a group moves its active member faders together while preserving their relative balance and retained bases. Editing an individual effective level changes only that input's base; it does not reset the group gain. **Base** shows the retained setting separately. Group Off disables member faders; **Edit base** can adjust a retained setting while the group stays Off, and Restore recalls the preceding group gain. Individually Off inputs stay Off.

- Open **Browse sessions & takes**, select a session and saved take, then **Load take** (or double-click it). **Play** automatically applies and verifies playback routing before starting audio when `mixer_ip` is configured; **Resume** rechecks it before resuming. Loading does not arm overwrite.
- If a complete take is selected through **Use this session**, Play loads that selected take and starts it in one serialized server command. It cannot silently play an older loaded take instead. Connection progress and playback failures are displayed beside Play.
- **Individual channels** returns each track to its original XR18 USB output. All other outputs are silent.
- Play, pause/resume, stop, and seek operate the Pi/XR18 transport. Playback position reflects submitted audio frames and can lead the audible output by the hardware buffer. Pause uses software transport control rather than relying on hardware pause support.
- Playback fills a read-ahead queue before starting, seeking or resuming. Track/output mappings are cached outside the per-sample reader loop. An ALSA underrun remains an explicit error; recording overrun behaviour is unchanged.
- Download individual tracks or the take as a streaming `.tar` archive from Library. Main LR WAV/MP3 downloads are in Room Control.
- The legacy software-render APIs remain for compatibility with existing saved data. They are not the Room Control Main LR export. Recording, console playback and Main LR capture are mutually exclusive.

Browser audio is for saved previews, not live input monitoring. Use XR18 hardware monitoring during capture. The first version has no overdubbing, timeline editor, built-in audio effects, physical controls, or hotspot setup. Mixer routing can be switched explicitly using the app's routing buttons.

## Pi installation

For this tagged build, follow the [fresh-install and Recovery guide](docs/pi-release-install.md).

Use Raspberry Pi OS Lite **64-bit**, a suitable Pi power supply, and a tested external USB recording drive. Connect the XR18 USB Type-B audio port to the Pi. Connect the Pi and browser device to the same router. Internet access is needed to install dependencies, not for normal operation.

### 1. Mount the recording drive

Inspect the existing filesystem; the installer does **not** partition or format drives:

```sh
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS,UUID
```

Use an existing ext4 filesystem, or preserve an existing NTFS filesystem using Linux's kernel `ntfs3` driver. FUSE/`ntfs-3g` mounts are not supported by the mount identity check. Replace `YOUR-UUID` below with its actual filesystem UUID. The installer never formats a filesystem.

```sh
sudo mkdir -p /mnt/xr18
sudo mount UUID=YOUR-UUID /mnt/xr18
findmnt /mnt/xr18
```

Add the following entry to `/etc/fstab` for boot mounting:

```fstab
UUID=YOUR-UUID /mnt/xr18 ext4 defaults,nofail,noatime,x-systemd.device-timeout=10s 0 2
```

The audio engine requires this mount. The web interface can open without the drive and report the outage if the bare mountpoint is unwritable by `xr18-studio`. Keep the bare mountpoint owned by `root` with mode `0755`. Before arming or recording, the application checks the mount point, UUID, permissions, and free space. Safely stop recording and shut down the Pi before unplugging the drive. See [recording-drive startup recovery](docs/xrsm-71-startup-recovery.md) for the NTFS recovery steps.

For an existing NTFS drive, first check it with a read-only `ntfs3` mount. Do not use `force` or remove hibernation files if it refuses a clean writable mount; repair/eject it properly from Windows instead. Use mount options that grant the service account's supplementary `audio` group access, for example the following **after verifying the actual audio group ID** with `getent group audio`:

```fstab
UUID=YOUR-UUID /mnt/xr18 ntfs3 defaults,nofail,noatime,uid=1000,gid=29,umask=0007,windows_names,x-systemd.device-timeout=10s 0 0
```

The `uid` and `gid` numbers are examples, not portable constants. The installer preserves NTFS mount-root ownership rather than applying ext4 permission changes. Recording throughput, synchronous writes, and interrupted-overwrite recovery must be tested on the actual NTFS drive.

### 2. Identify the XR18 ALSA device

```sh
arecord -l
aplay -l
cat /proc/asound/cards
```

Use the actual ALSA card ID, e.g. `hw:CARD=XR18,DEV=0`. Do not use an unstable numeric card index or a software `default` device. Linux card IDs can differ; the example is not a guarantee of your unit's name. Configure the XR18 for its full 18-channel USB interface in X AIR, rather than a stereo-only USB mode if offered by its firmware.

### 3. Install

Copy this source directory to the Pi, then run:

```sh
sudo bash deploy/install.sh YOUR-UUID /mnt/xr18 hw:CARD=XR18,DEV=0
```

The installer installs build/runtime packages, compiles the engine on the Pi, installs the Python service under `/opt/xr18-studio`, creates a dedicated `xr18-studio` account with audio-device access, and installs/enables both systemd units. It creates the empty `recordings` root and grants the service access to the mount root; session/take folders are still created only on Start. It changes no existing take ownership and formats no drive. Installation requires internet access.

Settings live in `/etc/xr18-studio.toml`. An existing config is copied to `.toml.previous` before installer updates. Set the ALSA card ID in the engine service as well as the config when changing devices. Restart **only while idle**:

```sh
sudo systemctl restart xr18-engine.service
```

On the installed Pi, open `https://xr18-soundengineer.local:8443` after trusting its local certificate. Plain HTTP on port 8080 is blocked on network interfaces and retained only through loopback for appliance checks and SSH-protected setup. Use a trusted local network; any device with HTTPS network access can operate the shared transport. HTTPS configuration, certificate installation and the separately locked OpenAI connection are described in [Song lookup and local HTTPS](docs/openai-and-https.md). Browser commands require same-origin JSON and a custom request header. The studio interface uses no third-party scripts, fonts or online assets; explicit song lookups require internet access and separately billed OpenAI API usage.

On appliances with the [Recovery gateway](docs/xrsm-72-recovery-page.md) installed, open `/recovery/` for startup diagnostics and **Retry Drive**. If the main web controller is down, the normal Studio URL opens Recovery automatically.

#### Local hostname on a Pi with two network connections

When Ethernet and Wi-Fi connect to different networks, advertising both addresses can send a browser to an unreachable interface. On this project's Pi, the recording LAN uses Wi-Fi. Configure Avahi to advertise `xr18-soundengineer.local` on that interface using IPv4, which matches the web service listener:

```sh
sudo python3 deploy/configure-hostname.py --interface wlan0
```

The helper requires an active IPv4 address on the selected interface and an existing Avahi installation. It backs up the Avahi configuration, applies persistent settings, and restarts only hostname discovery. It does not restart the recorder or disable Ethernet/system IPv6. DHCP address changes are advertised automatically; no Windows hosts-file entry is needed. If the recording LAN moves to Ethernet, rerun with `--interface eth0` after connecting it. Clients must be on the chosen local network and able to receive multicast discovery traffic.

### 4. Switch recording/playback routing

Configure `mixer_ip` as described below. The **XR18 routing** panel provides these controls while idle and unarmed:

| Button | Mixer changes |
|---|---|
| **Recording routing** | Assign channels 1–16 to matching physical inputs, select analog sources on channels and stereo Aux, and set all 18 USB sends to matching input sources at the Analog tap (dry, before channel processing). Preassign matching USB returns for the next playback. |
| **Playback routing** | Use the same mapping and dry USB sends, then select matching USB returns on all 16 channels and stereo Aux (USB 17–18). Works with both Individual channels and Stereo playback; unused Pi outputs are silent. |
| **Restore saved routing** | Restore the original channel input assignments, USB-return assignments/source switches, and USB-send sources/taps saved before the first switch. |
| **Check routing** | Read back current routing without changing it. |

Set listening levels in X AIR before switching: changing sources on all channels can change the audible output. Faders, mutes, gains, phantom power, effects, monitor sends, Main LR assignments and physical output destinations remain under X AIR control. Save your full mixer scene separately if you need a full scene backup.

Use **Arm new → Start → Stop** to record and **Load selected take → Play** for playback. Studio requests explicit approval before ordinary Arm replaces a custom patch. Return Live first if soundcheck hides a saved custom input mapping. Studio checks playback material before switching and holds the transport lock through routing verification and engine startup. If a switch fails, check the routing warning and verify the mixer directly. **Stop** alone can leave inputs on USB.

The explicit routing buttons remain available for setup and recovery. Startup, Disarm, Start and Stop do not switch routing automatically. With no `mixer_ip` configured, demos and manually routed setups retain their existing transport behaviour. With a mixer configured, it must be reachable for Arm/Play/Resume; losing the network during an existing USB recording does not stop capture.

The app identifies the device as XR18, reads a complete routing snapshot, and durably saves the original settings to `/var/lib/xr18-studio/routing-backup.json` before writing any parameter. This backup survives service restarts and is retained across repeated mode switches until a successful Restore; the next switch then saves a fresh original. Restore checks the mixer identifier so a saved profile is not applied to another device. The state file is on the Pi, independent of the recording drive; systemd's `StateDirectory` creates its directory. For development without systemd, set `routing_backup` to a file in an existing writable directory.

Every change is read back using a separate OSC socket, with retries for lost packets. Failure triggers a verified rollback attempt; if communication is lost, the UI reports that routing is unverified and retains the saved original for recovery. Mixer parameter changes are sequential, not an atomic hardware transaction. Power loss or another controller changing routing can interrupt a switch; use **Check routing** or **Restore saved routing** afterward. Do not change routing simultaneously in X AIR. Status is refreshed while idle; during transport the badge describes the last verified routing, not a continuous guarantee against external edits.

## Windows guest file share

To expose the attached recording drive over SMB, run this separately on the Pi:

```sh
sudo python3 deploy/share-drive.py YOUR-RECORDING-DRIVE-UUID
```

Use **Settings → Windows file sharing** in the app to enable or disable Windows access. The app shows the actual running state and share path. The choice updates Samba's startup setting and survives reboot. Disabling disconnects SMB file clients; recording continues independently.

Open `\\xr18-soundengineer.local\XR18-Drive` in Windows File Explorer. On this project's LAN the Ethernet address is also `\\192.168.1.63\XR18-Drive`. Recordings are inside the `recordings` folder. This is a writable guest share: no account/password is required, and anyone on the allowed local subnet can read, create, rename and delete files. If Windows initially offers your login credentials, connect as `guest` with an empty password (`net use \\xr18-soundengineer.local\XR18-Drive "" /user:guest /persistent:no`). Copy completed takes after Stop; do not edit/delete active recordings or their metadata. SMB file operations are independent of the studio transport.

The installer preserves the drive's filesystem and file permissions, checks its UUID, and uses the existing `xr18-studio` identity for share file access. It installs Samba with SMB2/SMB3, restricts this share to the Pi's Ethernet/Wi-Fi IPv4 subnets, saves the previous Samba configuration, and couples `smbd` to the drive mount. A per-connection UUID check refuses access if the intended recording drive is missing. It does not enable SMB1 or change Windows client settings. Re-running the installer preserves an existing disabled sharing preference.

Settings uses a dedicated socket-activated helper, restricted by socket permissions and peer UID to the studio service/root. The helper accepts only status or a boolean enable/disable request and controls only `smbd.service`. The recorder keeps its unprivileged identity and `NoNewPrivileges` restriction. Install the share helper before using this setting; without it the switch is disabled with an explanation.

Some Windows versions block guest SMB access or require signing, which guest sessions cannot provide. See [Microsoft's guest-access documentation](https://learn.microsoft.com/en-gb/troubleshoot/windows-server/networking/guest-access-in-smb2-is-disabled-by-default) if the share is rejected. On the Windows machine used for this project, guest access was already enabled and signing was not required when checked on 22 October 2026. Other Windows machines may differ.

## Development and automated verification

Linux (including WSL) is required for ALSA and the Unix socket engine. Windows Python alone cannot run the native engine.

```sh
sudo apt-get install g++ cmake pkg-config libasound2-dev libsndfile1-dev nlohmann-json3-dev python3-venv ffmpeg
cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build -j2
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest -q
.venv/bin/python scripts/demo.py
```

The demo binds to `127.0.0.1:8080` and uses a real compiled engine generating synthetic input without opening an audio device. It explicitly disables mount/UUID enforcement and creates `/tmp/xr18-demo-drive/` by default (override with `--drive`). Use a native Linux filesystem; WSL mounts backed by Windows/OneDrive can stall on synchronous writes and overflow the capture queue. These demo defaults must never be used for actual recording. Native tests are skipped unless the compiled Linux engine is available. CI compiles it and runs the full suite.

The engine uses a fixed single-producer/single-consumer capture queue (128 blocks of 1,024 frames), an independent disk writer, and a separate buffered playback reader. File I/O stays outside the capture loop. At 48 kHz, the queue holds approximately 2.7 seconds of input; it absorbs short storage stalls, not persistent slow disks. The engine reports overruns explicitly and does not silently resume a damaged take.

### API

All POST requests use `Content-Type: application/json` and `X-Studio-Client: 1`. Errors return `{ "error": "..." }`, normally HTTP 409 for transport/readiness conflicts or 400 for invalid input.

| Endpoint | Purpose |
|---|---|
| `GET /api/status`, `GET /ws` | Current transport, meters, drive status, errors, and rendering state |
| `GET /api/sessions` | Existing session names |
| `GET /api/sessions/{session}/takes` | Takes and incomplete attempts |
| `GET /api/takes/{session}/{take}` | Saved take, mix, and preview metadata |
| `POST /api/arm` | `{mode: "new" or "overwrite", session, take?, channels: [{input: 1..18, name}], sync_names?: true}`; automatic names use the latest successful mixer snapshot |
| `POST /api/refresh-names` | `{}`; refresh XR18 channel labels while idle |
| `POST /api/routing` | `{mode: "recording", "playback" or "restore"}`; save, apply and verify routing while idle |
| `POST /api/refresh-routing` | `{}`; read routing while idle |
| `POST /api/sharing` | `{enabled: true or false}`; enable/disable the Windows guest share and its startup preference |
| `POST /api/start`, `/api/disarm`, `/api/stop` | Recording/transport controls with `{}` |
| `POST /api/load` | `{session, take}`; loads without arming |
| `POST /api/play` | `{mode: "multitrack" or "stereo"}`; resumes if paused |
| `POST /api/pause`, `/api/seek` | `{}` or `{seconds}` |
| `POST /api/mix` | `{session, take, mix: {master_db, channels: [{input, gain_db, pan, mute, solo}]}}` |
| `POST /api/render` | `{session, take}`; render/queue saved mix |
| `GET /api/files/{session}/{take}/{filename}` | Range-aware audio delivery; append `?download=1` for attachment |
| `GET /api/archive/{session}/{take}` | Stream committed tracks and metadata as a tar archive |

Session names and path components are validated, and recording paths reject symlinks. The engine socket is private to the service account. Its protocol is newline-delimited JSON, one request/response per connection; only the Python service supplies filesystem paths.

## Automatic input names

Set `mixer_ip = "192.168.1.97"` (replace with your mixer's LAN IPv4 address) in `/etc/xr18-studio.toml`, then restart `xr18-web`. Prefer a DHCP reservation so that address stays fixed. No extra Python packages are needed.

The web service reads names over UDP port 10024 on startup and every ten seconds while idle. It sends argument-free OSC queries for `/xinfo`, `/ch/01/config/name` through `/ch/16/config/name`, and `/rtn/aux/config/name`. It requires a complete response from a device identifying as XR18 before replacing the cached names. Network work runs outside the transport lock and audio engine. A failed read keeps previous names and shows a message; recording remains available if the USB device and drive are ready.

The browser defaults to **Use XR18 names**. **Refresh names** requests an immediate update. Editing any input name switches that browser to manual names; checking the box restores automatic names. Blank mixer labels become `Input N`. A named stereo Aux gets `L` and `R` suffixes on inputs 17 and 18. Duplicate labels are preserved. Arming freezes the selected labels in the take metadata, including across browser reconnects. Later mixer edits never rename recorded takes. Manual mode preference is remembered in that browser, but unsaved manual labels are not persisted across a page reload.

These are mixer channel labels. Arm and **Recording routing** configure matching dry USB sends. Label syncing alone never changes mixer settings. An unavailable network connection does not interrupt an existing USB recording, but a new Arm/Play/Resume requires successful routing verification when the mixer is configured.

## Hardware acceptance test

Before relying on the recorder:

1. Run signal through all 18 inputs and confirm selected track/channel mapping and levels.
2. Record all 18 channels continuously for **at least two hours** at the intended rate. Check the reported `xruns` count remains zero, verify equal frame counts across tracks, listen for gaps, and inspect Pi temperature/power warnings.
3. Close/reopen the browser during capture and confirm transport continuity.
4. Test Arm new, successful overwrite, and an interrupted overwrite using expendable test takes. Confirm the previously committed take survives failure and only the selected take changes after success.
5. Test the disk reserve on a disposable test filesystem, and missing drive/device behaviour. Do not fill or disconnect a drive containing valuable recordings for this test.
6. Load the take and verify all 18 USB returns. Test pause/resume, seek, stereo preview, stereo USB 17–18, and downloads on desktop/mobile browsers.
7. Reboot and confirm the drive mounts, both services start, and the transport is unarmed.

Useful diagnostics:

```sh
systemctl status xr18-engine xr18-web
journalctl -u xr18-engine -u xr18-web -n 100 --no-pager
findmnt /mnt/xr18
cat /proc/asound/cards
vcgencmd get_throttled
```

For repeatable hardware checks, the supplied scripts create uniquely named, expendable validation sessions. Run them while the installed recorder is idle:

```sh
python3 scripts/check_drive.py --uuid YOUR-UUID
python3 scripts/hardware_test.py --duration 600 --silent-playback --report hardware-10min.json
python3 scripts/overwrite_test.py --report overwrite-report.json
```

The recording check uses all 18 real inputs. Its optional playback stage renders a fully muted stereo mix, so it verifies USB playback transport without testing audible routing. To perform the longer acceptance test later, change `--duration` to `7200`. Test recordings are retained for inspection.

Sources for the underlying interfaces: [Behringer XR18](https://www.behringer.com/en/products/0605-AAD), [ALSA PCM](https://www.alsa-project.org/alsa-doc/alsa-lib/pcm.html), [libsndfile API](https://libsndfile.github.io/libsndfile/api.html), [Raspberry Pi external storage](https://www.raspberrypi.com/documentation/computers/configuration.html), [kernel NTFS3 driver](https://docs.kernel.org/filesystems/ntfs3.html), [aiohttp server reference](https://docs.aiohttp.org/en/stable/web_reference.html), [OSC channel source controls in xair-api-python](https://github.com/onyx-and-iris/xair-api-python/blob/main/xair_api/shared.py), and [XAir wire protocol notes](https://github.com/stblassitude/xair-api-go/blob/main/WIRE_PROTOCOL.md). Routing parameters and zero-based assignments were also read back on the connected XR18 before deployment.


## Songs and rehearsal click

The **Songs** screen provides a saved song library, structured research with GPT-6.1 Terra and Light reasoning, arrangement/lyric editing, rehearsal capture and Showtime. Click and prepared offline spoken cues share the native audio timeline and leave on XR18 USB 17/18. Console routing remains under your control. Read [Songs setup, timing and verification](docs/songs.md) before stage use.

Reference stems add on-demand Replicate separation, synchronised Master/Stems controls and automatically updated offline practice packs. Stem generation preserves approved chord/lyric timing and the saved master alignment. See [reference stems, validation and deployment state](docs/xrsm-42-reference-stems.md).

The paired Showtime catalog supplies an optional `pack_revision` for the requested `practice_audio` format. After Studio has built a pack, repeated catalog requests can compare its verified revision using the song and retained-file fingerprints. A cold or changed entry omits the revision so the phone can check its manifest. Catalog requests never build a pack or encode audio.
