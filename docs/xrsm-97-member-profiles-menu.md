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
