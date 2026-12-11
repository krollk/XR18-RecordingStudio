# Practice catalogue release for the December member-menu Pi

The Pi release `studio-20261201-xrsm97-member-menu` builds Practice packs using a derived playback arrangement. It also serves individual catalogue charts and has a fast path for audio requests. [The main-branch catalogue change](https://github.com/krollk/XR18-RecordingStudio/commit/86ff887708305a447f0723232be89e346d7b1b7c) predates those differences. The [release patch](../deploy/patches/xrsm-41-catalog-on-member-menu.patch) applies the catalogue change to the three installed modules. The catalogue checks both the saved source and the projected playback arrangement before returning a known pack revision.

Use the verified member-menu release as the input. Apply the patch from its root with LF line endings. Check these SHA-256 values before preparing the release manifest.

| File under studio/ | Member-menu input | Catalogue candidate |
| --- | --- | --- |
| showtime.py | bc011dbddfdc89211af56aec03dd603c103658dc3f4b96c33534bf6fa3312cf4 | f307f783a817f8a6604ae85b4845beddd1ddee96d996eeff83eaccac18107154 |
| songs.py | d5e37f25d552c38697b2dfada570ea47c2d16fd9cdde61b18d7a48cc324fb280 | 23c3355486907fc82bf92e9cadba08e6cb62b41b824a13f55641eef231a1ba73 |
| web.py | b7f4e049596a4c6759b26cecdf8b99761803c4ea20df2ec78739ccb267911ea5 | 450a19bb15eab673dcd3c939cfd41bb2eed7d719ece0092485ede66413a7485b |

On 2 December, the isolated Pi candidate passed checks for cold and warm revisions, format separation, manifest eviction, a change to the derived arrangement alone, a refreshed revision and a change to the saved chart. Applying the patch to a fresh copy of the installed modules reproduced all three candidate hashes.

Before activation the Pi recorder and engine were idle. The library held 19 songs. The Samsung SM-X526B listed 20 local downloads and found two available updates. Its version check issued one catalogue request and 19 individual pack requests. Offline Practice played an existing multitrack download and its saved Take 3 in separate runs. Both reached bar 3. Take 3 reached -5 dBFS on its own input meter and used seven local WAV range reads. Neither run requested pack or audio data from the Pi.

## Deployment and the warm catalogue timeout

The guarded updater activated `studio-20261202-xrsm41-catalog`. On the SM-X526B both genuine song updates finished and both local revisions changed. The following refresh timed out after four seconds and displayed the offline message. With all 19 manifests warm, an isolated instance of the installed Pi code took 6,494 and 6,559 ms to return the catalogue because it projected every song’s playback words again.

The [second release patch](../deploy/patches/xrsm-41-fast-catalog-receipts.patch) applies on top of the member-menu compatibility patch. It fingerprints the word archive files once per catalogue request and checks the saved song, retained recording and timing map metadata before returning its known revision. A word evidence change prompts individual manifests to be checked again. Failed or racing evidence checks leave the receipt unknown. The asset request path retains its existing shortcut.

The r2 deployment exposed three changed charts from sorting otherwise equally ranked word evidence. We compared the two projections song by song, restored the live release’s traversal order and retained that order in the archive fingerprint. The tablet did not apply those three candidate updates. Before activating r3, all 19 derived arrangement hashes matched the original release. The three warm timings of the final staged candidate were 714, 701 and 699 ms.

The Pi activated `studio-20261203-xrsm41-catalog-r3` through the guarded updater. It reported the recorder and engine idle and the 19-song library checksum remained `f8de320adfa98b8a721da164eeedd5b9fee9dac596a2e3b07633a2decf03a458`. All 118 release files were verified during staging. The updater retained r2 as the immediately preceding release. The original member-menu release remains available for rollback. The final showtime.py SHA-256 is `349e5cf3dca80a488a953278fbc2141c7a462383a49e69d931a78640b53c025a` and playback_words.py is `3dfaaa526f10204ca9e3973964634977cb5407bfd2c4f6cc360c65f56e1fd489`. On Windows, applying the two patches with `git -c core.autocrlf=false apply` preserves those exact bytes.

On the physical Samsung, three consecutive warm refreshes took 799, 740 and 737 ms. Each made one catalogue request, zero individual pack requests and zero audio requests. Each returned 19 revisions matching the tablet’s local copies. The picker correctly retained the twentieth song, which was absent from the Pi catalogue. A cold server still builds receipts through ordinary manifest checks.

All ten [deployed-variant regression checks](../tests/member_menu_catalog_receipts.py) passed on the isolated Pi package, including archive-order changes, equal timestamps, changed evidence during projection, format isolation and manifest eviction. The upstream Linux Studio suite passed all 939 tests with its native test engine built.

## GitHub integration on 11 December 2026

The current Studio release source uses both catalogue patches directly. The patch files record the original member-menu rollout and remain available for reproducing that release. The integrated tree retains the catalogue and archived-chart regression tests and the Studio Pi mobile route boundary.
