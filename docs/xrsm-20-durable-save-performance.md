# XRSM-20 — Faster durable song saves

Follow-up to XRSM-19. The editor stayed in place after saving both lanes, but the Pi still took about seven seconds to complete the save. [XRSM-20](https://kelvinkroll.atlassian.net/browse/XRSM-20).

## Profile and change

The installed browser and Pi save fixture captured five both-lane saves using disposable copies of the song file and journal on the same recording drive. Before the change, the files were approximately 1.2 MB and 14.6 MB respectively. Median Pi request time was approximately 7.01 s, including 6.59 s in `Document.change`. The two journal writes took approximately 4.34 s combined. Streaming indented JSON took approximately 3.58 s across document writes, and file/directory sync took approximately 0.95 s. Serialization and sync counters are included in the write counters, not additional time. History size calculation, whole-history copies and related work accounted for part of the remainder; the profile did not isolate deep copy time independently.

`studio/edits.py` now writes the bounded undo journal as compact JSON using the buffered encoder in `studio/storage.py`. The journal schema, entries, digests, byte/entry eviction rules and readable song mirror stay the same. The document shares its own immutable history entries between transactions, copies incoming new data when it takes ownership, and keeps public readers detached. This avoids repeatedly cloning the whole journal. Other JSON callers retain the previous formatting by default.

The write sequence is unchanged: atomically write and sync the journal with recovery metadata, atomically write and sync the existing mirror, then atomically write and sync the journal with its final mirror fingerprint. Each write still flushes and syncs the file, replaces its destination and syncs the directory. There is no migration or history reset. The previous release reads both JSON layouts.
