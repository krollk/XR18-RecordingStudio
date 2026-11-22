# Intermittent Pi restart after the rainbow splash

On 22 November 2026 the owner reported an intermittent hang after the rainbow splash. The investigation used the running Pi over SSH and the Studio HTTPS gateway. The root cause of the reported failed attempt remains unknown. [XRSM-75](https://kelvinkroll.atlassian.net/browse/XRSM-75)

The owner confirmed that Studio was unreachable from a second device during the incident and returned after a physical power cycle. That makes an HDMI-only fault less likely. The observation leaves open whether Linux stalled during startup or booted without reaching the network. SSH confirmed that the Pi was still on the recovered boot during the follow-up.

## Observed boot

- The Raspberry Pi 4 Model B Rev 1.1 booted Linux from its microSD card. The boot FAT check completed. The kernel and initramfs in `/boot/firmware` matched their installed copies under `/boot`. The root filesystem was mounted read-write. The current kernel log showed normal microSD discovery and the firmware returned `throttled=0x0` for this boot. This snapshot covers the successful boot.
- The Linux HDMI driver took over the console and was driving HDMI-A-2 at 2560 × 1440 at 60 Hz. Its 4K/60 message comes from probing the display's available modes. The active mode and console status were observed after the system came up. [Raspberry Pi HDMI driver](https://github.com/raspberrypi/linux/blob/rpi-6.18.y/drivers/gpu/drm/vc4/vc4_hdmi.c)
- Systemd timed out waiting for the recording drive during startup, which blocked the audio engine and SMB file share. The WD USB device first appeared at 389 seconds after kernel start and its partition appeared at 396 seconds. The recording drive stayed unmounted during the checks. The logs establish when the drive appeared, with its physical connection state at boot unknown. Studio and Recovery both responded over HTTPS.
- The Logitech keyboard's USB port repeatedly reset and failed enumeration. The kernel reported these failures during the running boot. This makes the keyboard, its cable and its USB connection useful to isolate in a restart test.
- EEPROM firmware is dated 8 May 2025. The installed update utility reports a 23 September 2026 candidate. The journal is configured as volatile and retained only the current boot. Persistent kernel crash storage was empty. The prior firmware-stage failure has no retained trace from these checks.

The investigation used read-only checks. No reboot was initiated during diagnosis.

## Next controlled observation

While the screen appears stuck, refresh Recovery from a second device on the same network. If it updates, record the active display input, HDMI port and whether the monitor says **No signal**. If Recovery remains unreachable, record the green ACT LED pattern, including any repeated long and short flashes. Test an otherwise identical restart with the Logitech keyboard disconnected. If it still fails, compare a minimal setup with the known-good power supply, microSD, Ethernet and HDMI, reconnecting USB devices one at a time. [Raspberry Pi boot diagnostics and LED codes](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)
