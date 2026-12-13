# Gig checklist and recovery card

**XR18 Studio · XRSM-105 · 13 December 2026**

Save this page offline on both control devices before leaving home. A link to a page on the Pi is no help if the Pi is down.

**Use one operator per output mix. Record into a new take. Verify live inputs after soundcheck.** These precautions address faults reproduced with the current Studio software in simulations. No change was installed.

## Before leaving

- [ ] Bring a tested independent mixer controller, such as X AIR on a second tablet, with the correct mixer selected. Verify that it reaches the XR18 with Studio closed. Save a known-good live scene separately. A scene recall can change more than routing.
- [ ] Store the gig Wi-Fi details, the verified mixer address, Studio URL and **Recovery** URL on both devices. Keep them private. For this rig the documented gig LAN URL is [Studio](https://xr18-soundengineer.local:8443/) and [Recovery](https://xr18-soundengineer.local:8443/recovery/). Verify them on the actual devices. If using the Studio QR address, bookmark its `/recovery/` page too. Test certificate trust and name resolution with the internet and mobile data off. Never bypass certificate warnings.
- [ ] Keep the gig LAN private. Rehearse file sharing disabled during the set. Take a verified separate backup of irreplaceable work. Have an independent recorder ready if the set must be captured. Avoid software or firmware changes on show day.

## At the venue

1. **Connect.** Check the router, Pi Ethernet, XR18 client connection, XR18 USB cable and recording stick. Keep the stick in the previously tested black USB 2 port. Join the gig Wi-Fi and stay connected when the phone reports no internet. The home network address may be unavailable here.
2. **Prove both links.** Open Studio and Recovery. Check drive, controller and engine separately. “Online” in Recovery means the service is active. It cannot confirm that recording has stopped. In **Setup → Console & audio**, confirm the intended XR18. Verify fresh meter movement and actual levels against the independent controller. If Recovery says the volume cannot be verified while Studio looks healthy, do not try to force a mount or repair. Use the fallback recorder until the volume identity has been independently checked. A green connection badge alone is insufficient. If control is ambiguous, use the independent controller only.
3. **Check audio and storage.** Confirm USB detected, engine online, no recording or drive error and the intended rate, channels and session. Compare the Pi clock with the tablet. While stopped, disarmed and back on live inputs, correct it if necessary via **Setup → System & recovery → Set time from this device**. Budget about 9.33 GB per hour for 18 channels at 48 kHz/24-bit, plus the reserve, other files and extra time. Arm checks alone do not reserve a whole set.
4. **Finish virtual soundcheck.** Keep outputs under operator control before changing sources. Use **Return Live** after playback, including a failed start. Stop alone can leave inputs on USB. Verify the intended input selectors for every live source on the independent controller and confirm signal. Resolve any outstanding routing warning before the set.
5. **Establish ownership.** Agree who controls Main and each Aux. Do not share writes to the same output between Studio, XR Personal Mix and another controller. Avoid mix recalls, editing, backup jobs, exports and large transfers during capture. Use a previously rehearsed fallback if any essential function is unverified.
6. **Record.** **Before Arm**, confirm the standard recording patch suits the show. With automatic routing enabled, arming itself can replace custom live input assignments and USB sends. Disarm does not undo that switch. If the mapping is incompatible, use the independent recorder. Otherwise arm a new take with outputs controlled before the performance, then verify actual selectors and sends on the independent desk, destination and meters before Start. Confirm elapsed time advances and input meters respond. At the end, Stop once, wait for finalisation, and confirm a new complete take with expected duration and track count. Copy and verify it independently before deleting anything.

## If something goes wrong

| Symptom | What to do from the phone or tablet |
| --- | --- |
| Browser lost or frozen | Leave the Pi, mixer and drive powered. Rejoin the correct Wi-Fi. Try the saved Studio URL on the second device. Check current transport and destination before any action. Never repeat Start, Stop or a recall just because a reply was lost. |
| Studio unavailable | Open the saved Recovery URL. If it responds, note controller, engine, drive and share states. If both pages fail, check router power, link lights, Wi-Fi, local address and trust on both devices. A network outage also takes Recovery offline. Switch to the independent desk path if available. |
| No desk control | Stop moving faders. Check whether the independent controller can see the correct XR18. If so, make it the only writer. A direct application still needs a working mixer network. If the router is down, restore that network or use the pretested independent network path. Leave ongoing capture alone. Only while idle, try **Setup → Console & audio → Find / reconnect console** and read the levels back before resuming. |
| A level moves unexpectedly | Stop Studio edits on that output. Check actual levels on the independent controller, return the affected input to its intended level there and keep one controller in charge. Avoid a broad scene recall to fix one fader. |
| Silent after soundcheck | Do not raise levels to compensate. Confirm which sources are on USB. With outputs controlled, use **Return Live** and check actual input routing. If unavailable, the designated engineer should restore the documented live input selectors in the independent mixer app and verify signal before bringing outputs back. |
| Idle display disagrees with the engine, or recording status is unknown | Treat the take as active. Do not arm, overwrite, eject, reboot or remount. Reconnect and inspect status. If capture is essential, start the separate recorder. Resolve the disagreement in a quiet window before further Studio use. |
| Storage or save error | Preserve the drive and both versions. Do not overwrite, delete or repeatedly restart. If a replace operation failed, obtain an independent copy of the entire affected folder, including hidden files and generations, before restarting if feasible. After confirmed stop, inspect **Library → Trash & recovery**. Recover to a new take. With the drive missing, an empty Songs list can be misleading. Keep unsaved edits separately and check the saved version after reconnecting. |
| Member profile unavailable | Use direct XR Personal Mix control only on the assigned output if it is already configured and verified. Do not reapply a failed recall blindly. Refresh, compare actual console levels, then decide whether another action is needed. |

If neither Studio nor an independent controller is reachable, **there is no guaranteed phone-only way to regain control**. Preserve the existing mix, avoid a blind power cycle and use the rehearsed contingency. Only consider drive checks, Retry Drive, release rollback or shutdown after confirming recording is stopped, routing is safe and the recordings are protected.

[Review and priorities](../xrsm-105-headless-review.md) · [Hardware rehearsal](qualification.md)
