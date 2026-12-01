# XRSM-97 - Member profiles navigation

Member profiles is now a dedicated Studio screen directly below Library in the sidebar and phone screen menu. Its address is `/#/members`. Room Control no longer includes the Member profiles button in Room tools. The previous Live controls back button was removed because profiles is now a peer workspace.

Profiles continues to use the existing management API for members, saved mixes and paired phones. The screen reads console destination labels independently and keeps numbered Aux choices when the console is unavailable. Leaving profiles no longer keeps Room Control mounted and polling in the background.

## Verification

- TypeScript project build and Vite production build passed.
- Headless Chrome against the packaged UI, using disposable API fixtures, passed direct address loading, member loading, document title, desktop and phone menu ordering, browser reload, phone navigation and menu dismissal, and opening the New member dialog. No page errors were observed.
- Reviewed all three changed React components for hooks, navigation semantics, cleanup and preserved profile operations.
- No live profile changes, recalls, console adjustments or Pi deployment were performed. The existing Vite chunk-size warning remains.

## Release and rollback

The rebuilt packaged UI is included. Deploy through the normal guarded release process when requested. Reverting this issue's commit and rebuilding restores Member profiles under Room Control; no data migration is involved.

## Pi deployment - 1 December 2026

The guarded Studio updater activated `studio-20261201-xrsm97-member-menu`. The verified rollback target is `studio-20261128-xrsm94-save-exit`.

The implementation checkout predates the installed XRSM-94 interface. For this rollout, source commit `6de5e2801edd1094c2020ffb5715a291f9d709dd` supplied the installed frontend baseline. Its rebuilt entry bundles matched the installed asset names; all eight original UI files matched the installed hashes after CRLF-to-LF normalization. Only the three-component navigation patch from `a133f55` was applied to that baseline, then TypeScript and Vite passed and the packaged desktop/phone browser checks passed again. The deployed entry is `index-pDe-NCXd.js` and the Songs bundle is `Songs-DTO9OrI_.js`.

Staging cloned the installed application and native engine, replaced only `studio/static/ui`, and generated a new root-owned release manifest. All 110 non-UI files retained their previous hashes. All 118 candidate files and all 118 previous-release files passed manifest verification. All eight served interface files matched the prepared UI. The saved-song catalog hash matched before and after deployment.

Chrome used the normal trusted HTTPS address at desktop (1440 pixels) and phone (390 pixels) widths. It verified Member profiles immediately below Library, direct `/#/members` loading, phone menu navigation, reload, and removal of the old Room tools button. No page errors were observed. No profiles were created, edited, paired or recalled. The Pi ended idle with its engine online and no storage error. No mixer playback or physical audio test was performed for this navigation-only update.

The configured identity-only SSH alias rejected its key initially. The existing Pageant configuration connected successfully with `ssh -F ~/.ssh/pageant-xr18.conf xradmin@192.168.1.63`; no credential changes were required. Rollback is available through Setup's guarded previous-release action. The installed rollback release was verified but not activated during this rollout.
