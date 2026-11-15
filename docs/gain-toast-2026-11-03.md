# Gain feedback without mixer reflow — 3 November 2026

Installed **studio-20261103-gain-toast**, retaining **studio-20261103-laptop-fit-final** for rollback.

The inline “Confirming with XR18…” status increased the measured gain-tools row during each save, shortening and then lengthening every Room fader. Progress and successful confirmation now use one fixed toast outside the workspace flow. Success disappears after 2.4 seconds; the dismiss target is 44px. Failed confirmations produce a persistent error toast and retain the existing error explanations. Existing stale-value invalidation, gain readback, write guards and phantom confirmation are unchanged.

The toast uses a native manual popover where supported, with a fixed-position fallback. Its portal belongs to the active dialog so it remains accessible and dismissible while editing gains. When that dialog closes, the toast moves back to the document. It takes no automatic keyboard focus and introduces no animation. Observer and timeout cleanup are included; request identifiers prevent older completions from replacing newer feedback.

## Verification

- TypeScript/Vite production build, 370 Python/native tests, 26 JavaScript tests and 17 touch/step checks passed.
- A simulator-only middleware delayed write responses by two seconds. Four before/pending/success/after captures covered Room at 1536×864, Room at 1536×740, the full gain dialog with USB Trim, and Room at 320×568.
- Desktop frame dimensions, all strip/fader positions and heights, and document scroll position matched exactly through routine writes. The old in-flow progress text was absent. At 320px, strip/fader geometry and page position also matched; the browser added 15px of horizontal-scrollbar space without moving the channels. Toasts remained within the viewport.
- Successful toasts disappeared automatically or through their dismiss button. The gain-dialog toast appeared in the accessibility state and could be dismissed there. A simulated failed readback produced an alert that remained visible until dismissed.
- Simulator phantom enable/disable retained confirmation and restored Off. Its success toast stayed visible after the confirmation dialog closed, moving to the document as intended. Browser warning/error logs were empty.
- Installed read-only checks confirmed the new bundle, retained 251px Room rails, a document height of 864px at 1536×864, no vertical frame overflow, and gain-dialog focus restoration. No production gains or phantom settings were operated.

Both release-manifest and served-asset hashes match the tested package. Only browser assets changed. All 261 captured mixer/routing scalars, saved libraries for seven destinations and member profiles matched after installation and browser checks. The recorder finished idle with live routing, an online engine, zero reported overruns and all three services active.

Protected backup: `/var/lib/xr18-appliance/gain-toast-install-0tdubxtz/state-before.tar.gz`. Detailed evidence and the exact three-source-file patch are in `artifacts/gain-toast-20261103/`. Physical laptop scaling, touch hardware and screen-reader announcement behavior were not exercised.

Simulator verification of the floating confirmation:

![Gain confirmation toast with unchanged mixer geometry](assets/gain-toast-success-20261103.jpg)
