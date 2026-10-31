# Offline recording clock — 26 October 2026

Installed on the Pi as `studio-20261026-clock`. Previous app release `studio-20261025-r2` remains available for rollback. The existing ARM audio engine was retained.

## On the road

1. After powering on, connect a phone or tablet with the correct date and time to Archer Wi-Fi.
2. Open `http://192.168.0.163:8080` and select **Setup → System & recovery → Date & time**.
3. Stop/disarm transport and Return Live if needed. Choose **Set time from this device**, check the displayed time, and confirm.
4. Wait for **Pi clock set from your device**, then record normally.

Internet and mobile data are not required. Repeat after each offline power-on: this Pi 4 has no battery-backed real-time clock. The Pi time zone remains Europe/London, including its normal daylight-saving rules. Recording manifests store UTC timestamps. Existing recordings are not retimestamped. Automatic network time synchronization stays enabled for home use.

## Implementation and checks

The browser sends its current epoch milliseconds only on confirmation. The studio and root appliance helper both verify idle state. Rendering, downloads, backups and unrestored soundcheck routing block the operation. A monotonic deadline rejects delayed requests before the web-helper timeout, and a disconnected browser does not release the transport until the operation finishes. Only integer dates in 2024–2099 are accepted. The helper uses the system clock API without disabling NTP. A device-sync marker is valid only for the current boot.

- Python/native regression suite: 231 passed.
- Node interface tests: 18 passed.
- TypeScript/Vite production build passed.
- Installed service/helper hashes matched local sources. Web, engine, appliance and SMB services were active.
- Browser confirmation and successful clock setting verified on the installed Pi release. NTP remained enabled.
- User confirmed phone/tablet clock sync succeeded on Archer Wi-Fi with WAN unplugged. The Pi's web log independently shows a successful clock request from the Archer client at 192.168.0.221 at 21:30:24 UTC.
- User reported that a new test recording displayed the correct date and time. The subsequent saved-take list still showed the earlier 20:52 take as newest; independent verification of a new take is pending identification of the test take.

Evidence and the prepared update are in `artifacts/clock/`, including `clock-sync-installed.png` and `pi-clock-verification.json`. The preparation script retained a root-owned copy of the old helper under `/var/lib/xr18-appliance/clock-install-*/xr18-appliance.before.py` on the Pi. WAN connectivity was subsequently restored: the XR18 replied through 192.168.1.63:10024 during the X AIR Edit connection check.
