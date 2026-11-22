# Stem storage maintenance and recovery

[XRSM-76](https://kelvinkroll.atlassian.net/browse/XRSM-76)

Studio keeps six 48 kHz float WAVs for live playback. New generations still
calculate the checksums for the eight-second practice PCM blocks. A
`pcm-recipe.json` beside the generation manifest records that the blocks can
be rebuilt from the WAVs. The temporary PCM used by a successful split is
released when it has been hashed. The song and version bindings continue to
point at the original generation ID and its manifest.

For a new practice download, Studio can rebuild the PCM on the USB drive while
idle. Version 3 Opus encoding uses a temporary PCM copy unless a verified
version 2 cache is already available. Version 2 downloads use a cache published
after every block matches its original checksum. A later maintenance window
can reclaim these caches. The download protocol and the device's existing
verified-pack replacement behavior are the same.

The split checks space for retained cloud downloads, local conversion scratch,
final WAVs and temporary practice PCM, plus the recording reserve. Before
conversion it checks again. A failed local conversion with a complete input and
downloads can resume locally. Failed-job cleanup retains those paid downloads
and their prediction ID.

## Report and reclaim

Run the command from the candidate release directory on the Pi. The default
action reports allocated file bytes, free bytes on both filesystems, each
generation's library binding, and qualifying caches and job workspaces.
`pcm_candidate_bytes` reports legacy PCM that still needs a checksum comparison.
Check the JSON `errors` array and the process exit status.

```sh
sudo -u xr18-studio /opt/xr18-studio/.venv/bin/python -B -m studio.stem_storage
```

For a pilot, select the full generation IDs from the report. Repeat
`--generation` to select a current generation and a historical one. Verify the
separate backup and leave enough USB space to rebuild one generation. At the
approved maintenance window, stop both Studio services and run the change as
the Studio user.

```sh
sudo systemctl stop xr18-web.service xr18-engine.service
sudo -u xr18-studio /opt/xr18-studio/.venv/bin/python -B -m studio.stem_storage \
  --apply --generation CURRENT_GENERATION --generation HISTORICAL_GENERATION
sudo systemctl start xr18-engine.service xr18-web.service
```

Review any error before starting playback checks. A checksum mismatch leaves
the original PCM in place. Omitting the ID filter also includes eligible stem
workspaces. The command preserves unknown workspaces and the provider files
needed to resume a failed split. It reports both the bytes of files removed and
the change in filesystem free bytes. The small recipe files and concurrent
filesystem activity can affect the latter.

## Backup and release rollback

Backups retain the six WAVs, generation manifest, and either the verified
recipe or the original PCM. Keep any existing backup through the pilot. To
recover from a compact snapshot, restore its generation files to the same
reference and generation paths along with the saved song and version files.
Studio verifies practice PCM against the saved manifest when it rebuilds it.

Before switching to a release that requires PCM in the generation directories,
stop both Studio services and run the rehydration command from the new
release. Run it across the whole library. It uses the recording drive and may
need space for both a temporary rebuild and the restored files. After it
finishes successfully, restart the current release and use the guarded
rollback control. Studio checks for missing legacy paths before switching to
an older staged release.

```sh
sudo -u xr18-studio /opt/xr18-studio/.venv/bin/python -B -m studio.stem_storage --rehydrate
```

## Pi observations

Before the pilot, the Pi reported about 1.97 TB free on the USB drive and
2.44 GB free on the microSD system filesystem, which reported 92% use.
The SSH account could read about 506 MB in the user's pip cache and 454 MB
in a worker pip unpack directory. Both were dated 11 November 2026, and
the process listing showed no installer process under that account at the
time. These are candidates for review during system-card maintenance. The
worker environment, model caches and private job state require an inventory
and dependency check before reclamation.

An isolated fixture on the Pi USB drive used two 9.25-second synthetic
generations, one current and one historical. Compaction reclaimed
21,315,584 allocated PCM bytes. Filesystem free space increased by 21,311,488
bytes. Both Opus and PCM built and matched their expected checksums. A separate
simulated native engine switched stems and sought to frame 60,000 before and
after compaction. In this fixture the first advancing frame arrived in
49–57 ms before compaction and about 35 ms after it. Cache and system load
were uncontrolled. Rehydration restored both original PCM sets. The fixture
used synthetic audio and simulated output.

The final Linux pass reported 158 checks passed. Two drive-check cases
were excluded after reproducing the same missing mock stat field on the
untouched baseline. All four JavaScript PCM worklet checks and the Chrome
practice playback fixture passed. A separate Chrome check downloaded new PCM
and Opus packs and interrupted each refresh. IndexedDB still supplied both
previous complete packs with networking disabled.

## Production deployment

On 22 November 2026, the Pi activated `studio-20261122-xrsm-76-stem-storage`
from [dbac5e1](https://github.com/krollk/XR18-RecordingStudio/commit/dbac5e1a2210688d76fbe6a43385862dd83a24f1)
through Studio's guarded updater. The candidate used the installed
`studio-20261122-xrsm-74-pi-power` package as its base. The six modified
backend files matched their Git baselines after line-ending normalization.
Eight backend files changed in the package. The other 122 runtime files,
including the UI, research worker and engine, matched the installed base.

The root-owned package passed all 130 file checksum checks. After
activation Studio reported idle, the engine reported stem support, and
the USB drive was mounted read-write. The served UI checksum matched the
release. The Songs API returned the same full-library checksum before and
after activation, with 15 songs and 12 stem bindings.
After removing the temporary staging copy, the system card reported about
2.42 GB free.

`studio-20261122-xrsm-74-pi-power` remains the rollback target. All 128
files in its release manifest passed checksum verification. The isolated
fixture checks covered PCM rehydration.

## Production stem reclamation

On 22 November 2026, the USB drive gained **4,119,625,728 bytes** of free
space. Free space went from 1,968,677,089,280 to 1,972,796,715,008 bytes.
The 12 saved stem generations yielded 3,840,372,736 allocated bytes in
PCM and 279,171,072 allocated bytes in derived practice caches. The
dry run found 12 current generations.

An administrator ran the read-only inventory because an older root-owned
job directory blocked the service-account report. The Studio service
account then ran the installed compaction and cache checks on the 12
reviewed generations. The backup service was unconfigured. Each set's
retained PCM and six playback WAVs matched the committed checksums before
reclamation, and regenerated PCM matched every committed chunk. The first
production set also passed on-demand PCM regeneration after reclamation.

The maintenance run took about seven minutes and 15 seconds. Studio
returned idle with the audio engine online and XRSM-76 active. The saved
library fingerprint matched across the restart. All 426 protected files
matched their pre-cleanup hashes, including retained references, timing
and version records, stem manifests and take metadata.

The older-release guard correctly requested PCM rehydration. Physical
XR18 playback qualification remains pending.

## System-card cleanup and home directory audit

On 22 November 2026, the system card gained **956,739,584 bytes** of free
space. Free space went from 2,416,590,848 to 3,373,330,432 bytes, and
reported use fell from 92% to 89%. The full administrator-readable
`/home/xradmin` inventory went from 8,759,205,888 to 7,802,466,304
allocated bytes.

The Pi checked running installers, process paths and open files, then
purged xradmin's pip cache through pip and removed 89 reviewed
`pip-unpack-*` directories as xradmin. All 89 were at least ten days
old and contained wheels, source archives or wheel metadata. The cache
released 498,651,136 allocated bytes and the unpack directories
released 458,088,448. Studio stayed idle with its engine online on
`studio-20261122-xrsm-76-stem-storage`. The USB drive reported
1,972,796,715,008 free bytes on both measurements.

The Hugging Face model-cache review is recorded below.

### Rust cache and incomplete installer archive

The second pass on 22 November 2026 reclaimed **1,009,782,784 bytes**.
The system card went from 3,373,330,432 to 4,383,113,216 free bytes, and
use fell from 89% to 85%. Allocated space under `/home/xradmin` fell
from 7,802,466,304 to 6,792,683,520 bytes.

The two targets were the 768,344,064-byte `.cache/puccinialin` Rust
and Cargo build cache and the 241,438,720-byte
`song-audio-worker/tmp/tmp11kvvabn` installer artifact. The file had
a ZIP entry for `functorch/` and its central directory was unreadable.
The Pi checked running builds, open files, toolchain aliases and the
installed Studio configuration before removal. The two paths were moved
aside as xradmin, Studio health was checked, and their contents were
then removed. Studio reported idle with its engine online. The USB
drive reported 1,972,796,715,008 free bytes at both checkpoints.
Future Rust package builds may need to download the cache again.

### Home audio-worker environment archive

On 22 November 2026, the Pi wrote a 488,979,211-byte archive and checksum
sidecar under `/mnt/xr18/.xr18-maintenance-archives/`. The archive is named
`xradmin-audio-worker-venv-20261122.tar.zst`. Zstandard's integrity test,
tar's comparison with the source, sample extraction of `pyvenv.cfg`,
`bin/python` and `bin/pip`, and verification of the published SHA-256
checksum all passed.

The readable process and configuration checks found no current Studio
consumer. The installed Studio services have home-directory isolation,
and the local audio and timing-repair modules name
`/opt/xr18-studio/song-audio-venv`. A NumPy and PyTorch calculation ran
from that environment. The home copy is referenced by the manual
`install-runtime.py` installer, the dated `start-sympathy.py` test and
three old pip build scratch files.

The administrator audit checked private scheduled and job paths as well
as running processes, service settings and launch aliases. It found no
active references, running users or launch aliases for the home copy.
The two manual callers and old pip build scratch were reviewed.

The Pi verified the USB archive checksum again and confirmed the source
still matched the archived snapshot. NumPy and PyTorch calculations ran
as the Studio service user in the installed environment both before and
after the home copy was moved aside. Studio stayed idle with its engine
online. The Pi then removed the held source as xradmin.

The system card gained **1,721,511,936 bytes**. Free space increased from
4,358,254,592 to 6,079,766,528 bytes, and reported use fell from 85% to
79%. The full xradmin home inventory decreased from 6,795,034,624 to
5,073,522,688 allocated bytes.

To use the archived environment again, first verify the checksum in the
archive directory. If the original path is vacant, extract the archive
as xradmin under `/home/xradmin/song-audio-worker`. The manual scripts'
Python launchers expect that location.

### XRSM-3 reference baseline archive

On 22 November 2026, six XRSM-3 reference recordings and their manifests
were independently verified and copied to
`/mnt/xr18/.xr18-maintenance-archives/xrsm-3-test-files-20261122/baselines/`.
Each recording matched the SHA-256 in its original directory name. The
12 baseline files total 29,387,797 bytes. The sibling
`baseline-report.json` preserves provenance, and verification of all 13
files against the published `baselines.sha256` passed.

The readable process, service and script audit found no current Studio
consumer of `/home/xradmin/xrsm-3`. Historical XRSM-3 validation and
deployment harnesses reference that path. A rerun of those tools would
need the relevant historical files restored there.

The administrator audit completed after sudo sign-in. It found no running
process, service, private job, scheduled entry or launch link referring
to the old test directory. Four baseline recordings also matched copies
in the production reference store. All six are available in the separate
USB baseline directory, including the two historical recordings without
a production copy.

The Pi wrote `xrsm-3-test-files-20261122.tar.zst` in the same private
USB bundle. The 459,177,313-byte archive contains 4,752 regular files.
Its compressed integrity, source comparison, manifest of 5,232 paths,
published SHA-256 and test extraction of all six baselines and their
provenance passed. The archive's SHA-256 is
`4e0de8dc7b5e0dbb052791fc7154317c8a1d25e8a6a242d79b08434f63361fa5`.

The Pi set the source directory aside, verified the current Studio
release and saved-library fingerprint, then removed the original.
Studio's web service and audio engine were active afterward. The
system card reclaimed **1,068,326,912 bytes**. Free space increased from
6,025,306,112 to 7,093,633,024 bytes. The administrator-readable
`/home/xradmin` inventory fell from 5,073,534,976 to 4,005,208,064
allocated bytes.

For a historical rerun, verify the archive checksum beside the USB
archive. Extract it as administrator to `/home/xradmin` when the
original `xrsm-3` path is vacant so the original ownership and paths
can be restored. The independent `baselines.sha256` verifies the
directly accessible baseline copy.

### Home Hugging Face model cache archive

On 22 November 2026, the administrator checked active processes, service
and scheduled-job configuration, private job state and symlinks. The
audit found no user of `/home/xradmin/.cache/huggingface/hub`. The
installed on-device song-audio worker sets `HF_HOME` to
`/var/lib/xr18-studio/audio-models`. HTDemucs handles stem separation.
Whisper medium English handles lyric transcription and alignment, and
Whisper small English is used for an alternate vocal alignment pass.

The ten model snapshot files in the home and Studio caches matched by
SHA-256 across the same three pinned revisions. The Studio copies had
independent files and all snapshot links resolved within Studio's cache.
The Pi archived the complete home `hub` directory, including shared
blobs and snapshot symlinks. The home cache's sibling directories and
Studio's private cache and transfer bundles were outside the cleanup.

The 1,929,127,679-byte archive is at
`/mnt/xr18/.xr18-maintenance-archives/hf-home-model-cache-20261122/xradmin-huggingface-hub-20261122.tar.zst`.
Compressed integrity, source comparison, the manifest of 72
paths, and sample extraction and checksum comparison for all three
model snapshots passed. The archive's SHA-256 is
`c0f7621aca969f3fcaa5c7ecd16350cd6d94e01fcfa11b4bc1b6ad2a32a497cc`.

With the home copy held aside, the worker Python running as the Studio
service user resolved and read the required files from all three pinned
models in offline mode. The web and engine services were active afterward
on `studio-20261122-xrsm-77-section-timing`. Model verification covered offline file lookup and
readability. Full separation and transcription inference were outside
this maintenance check.

The system card reclaimed **2,100,789,248 bytes**. Free space increased
from 7,076,524,032 to 9,177,313,280 bytes, and reported use was 69%. The
administrator-readable home inventory decreased from 4,005,240,832 to
1,904,451,584 allocated bytes.

To restore the home copy, first verify the adjacent `.sha256` file from
the archive directory. If the original `hub` path is vacant, extract the
archive as administrator to `/home/xradmin/.cache/huggingface` using GNU
tar with `--zstd --numeric-owner --acls --xattrs -xpf` to preserve
the original ownership, metadata and paths.

### Cloud model transfer bundle archive

On 22 November 2026, the administrator checked installed services and
workflow code, scheduled configuration, private job records, process
arguments, open files and mappings. No running or configured job
referenced either transfer directory. The sole saved job reference was
an uploaded part's filename in a completed research job's API receipt.
The manual `package_cloud_models.py` script can write the 32 MiB
layout. The installed hosted workflow uses native cloud analysis and
the on-device worker uses `/var/lib/xr18-studio/audio-models`.

The Pi preserved two historical model-bootstrap layouts from
`/var/lib/xr18-studio`. The `cloud-model-transfer` directory held
32 parts split at 64 MiB. The `cloud-model-transfer-32m` directory
held 63 parts split at 32 MiB. Both manifests describe the same ten
pinned files for HTDemucs, Whisper medium.en and Whisper small.en.
The directories occupied 2,100,744,192 and 2,100,633,600 allocated bytes,
respectively.

The USB archive at `/mnt/xr18/.xr18-maintenance-archives/cloud-model-transfer-bundles-20261122/xr18-cloud-model-transfer-bundles-20261122.tar`
is 4,201,410,560 bytes. Verification matched the original manifests,
checked SHA-256 for all 95 parts and verified the complete set of
99 archive paths and their ownership, modes and timestamps.
Both manifests and the final part of each layout were extracted to USB
scratch and matched their checksums. Both layouts reassembled to the same tar SHA-256.
The published archive's SHA-256 is `b89f4c7c23142f30e1963ea241d4041f518948007ba4b9eeb05ebaf906ceb085`.

The Pi repeated the dependency audit before moving the sources aside.
Studio was idle with the engine online on `studio-20261122-xrsm-77-section-timing` with the
bundles held aside and after retirement. Both Studio services were
active afterward. No paid cloud job was started for this check.

Removing the verified bundles reclaimed **4,201,377,792 bytes**.
System-card free space rose from 9,171,349,504 to 13,372,727,296 bytes, with
54% used. USB free space went from 1,969,101,070,336 to 1,964,899,553,280
bytes over the maintenance run.

For a historical bootstrap, first verify the adjacent `.sha256`
file. When the original directory is vacant, extract the required
top-level bundle from the archive as administrator under
`/var/lib/xr18-studio` using GNU tar with
`--numeric-owner --acls --xattrs -xpf`. Each restored directory
contains the original chunk layout and its own part manifest.

### Cancelled local audio job archive

On 22 November 2026, the Pi measured 1,059,565,568 allocated bytes in
`/var/lib/xr18-studio/song-local-jobs`. Both records were cancelled.
The `separation-chunks` directories accounted for 796,332,032 bytes
in job `96c74017-4aa2-4c80-bcd4-168a830a2143` and 249,208,832
bytes in `pi-trial-cache-20261112`. The largest files were the
decoded input WAVs, per-chunk WAVs, and temporary HTDemucs output.

The administrator audit found no active job, process, or configured
service referencing either separation cache. The active Studio
release retires local model start and resume. Installed cloud code
still reads the UUID job's `reference.webm` and `song.json`.
Both job directories retained their original audio, job status and
other metadata. The saved reference under the recording drive matched
the SHA-256 of both job references.

The complete job directories were archived to
`/mnt/xr18/.xr18-maintenance-archives/cancelled-local-audio-jobs-20261122/xr18-cancelled-local-audio-jobs-20261122.tar.zst`. The 983,206,673-byte archive passed Zstandard's
integrity test, comparison with the original trees, a 132-path
inventory check, and sample restore of six files. Each job's
restored sample included its job record, reference audio and one
separation WAV. The archive SHA-256 is `46d5d5f34bd847c6bd707626d32f27a8f678c06d6a8da407160730c13f27ebc6`.

With the separation folders held aside, the service account checked
the reference SHA-256 at the original job path and decoded the
legacy preflight's 30–70 second interval locally. The cancelled
job's status endpoint still responded, the saved song library and
reference checksums matched, and the web and engine services were
active on `studio-20261122-xrsm-77-tail-recovery`.

The Pi removed just the two separation caches. It reclaimed
**1,045,540,864 bytes** on the system card, taking free space from
13,255,979,008 to 14,301,519,872 bytes. The job root then occupied 14,024,704
allocated bytes.

To restore the separation caches, verify the adjacent `.sha256`
file and extract the two `separation-chunks` members as administrator
under `/var/lib/xr18-studio/song-local-jobs` when those paths are
vacant. Use GNU tar with `--zstd --numeric-owner --acls --xattrs -xpf`
and specify the `<job-name>/separation-chunks` members to preserve
the live job metadata. The full archive also contains the job
records and original reference audio.

### Timing-repair analysis WAV archive

On 22 November 2026, the Pi measured 832,610,304 allocated bytes in
`/var/lib/xr18-studio/timing-repairs`. The initial inventory showed 344
ready jobs, including 159 with applied timing history. The largest
groups were 350 listening-review WAVs at 346,918,912 bytes, 344 job
records at 131,358,720 bytes, and 334,843,904 bytes of chord and lyric
analysis WAVs.

The installed worker uses the analysis excerpts while processing a
repair. Completed results, review choices and applied timing live in
the job records and song version history. The listening-review WAVs
remain directly available at their existing URLs. Those clips, repair
records, evidence, saved timing and version history are outside the
archive's removal scope.

The Pi wrote a 308,404,288-byte archive to
`/mnt/xr18/.xr18-maintenance-archives/timing-repair-analysis-wavs-20261122/xr18-timing-repair-analysis-wavs-20261122.tar.zst`.
It contains 344 reviewed paths: 112 chord analysis WAVs, 130 section
alignment WAVs and 102 phrase alignment WAVs. Compressed integrity,
original-source comparison, the complete member list and sample
restores from all three groups passed. The archive SHA-256 is
`457225d3f7e5651021a8d5d9f31c7bdf030c9064e6cbc955a2d8480f857fc727`.

Two sampled repair records and their existing review-audio links were
read successfully. A saved historical version preview verified its
retained audio and returned its beat map, alignment and listening
checks. Ongoing playback and timing edits interrupted final removal
verification. The Pi restored the temporarily held files without
deleting them. The last check found all 344 original WAVs on the
system card, **0 bytes reclaimed**, 14,250,881,024 bytes free, and
both Studio services active. The timing-repair directory then used
842,563,584 allocated bytes.

Reclamation is pending a quiet maintenance window. Verify the
published `.sha256`, compare the exact archive members against the
originals, check that both Studio and its audio engine are idle, and
record preserved timing and version evidence immediately before and
after the test hold. Additional repair files created since the
archive need their own qualification.
