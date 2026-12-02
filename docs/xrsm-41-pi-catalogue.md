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

Candidate release name: `studio-20261202-xrsm41-catalog`. Rollback release: `studio-20261201-xrsm97-member-menu`. Activation and post-deployment validation are pending.
