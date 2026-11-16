# XRSM-21 — Faster first song opening and clearer review indicators

Opening a saved song from the compact Songs list previously fetched the full library. The browser now requests one full song. If the catalog revision is stale, the Pi returns the latest compact catalog alongside that song from the same snapshot. Opening directly from a song link uses the same detail request. Library-wide editing and export still use complete records, with the existing revision checks.

The Pi had valid approvals for both lanes in all six Hypersonic Missiles sections. The old lyric icon was amber because it gave every idle song with timed lyrics the same label. The catalog now exposes whether the saved lyric reviews still match the current lines and preserves repaired lyric positions. The book icon shows green when the lyric-bearing sections are reviewed and all lyric lines have timing. An incomplete lyric timeline still shows its coverage.

The headphones show the separate check-by-ear status for the retained reference. The Pi reported zero of six sections checked by ear for this song. The tooltip now shows that count, and the icon turns green when the current reference and alignment have valid checks for every section. Section lane approvals and reference checks remain separate records.

The TypeScript/Vite build, desktop and mobile Songs browser suite, and 68 targeted Python tests passed. The checks covered the one-song response, direct links, reconnect, a stale catalog revision, acceptance invalidation after a lyric edit, and existing editing, timing, reference and history behavior. The browser suite caught a reconnect case that replaced an open song with its compact record. The corrected reconnect refreshes that song alone.

On the Pi, the previous and staged code returned the same full library and history from one disposable snapshot. Hypersonic Missiles took approximately 120 KB as a one-song response, compared with 776 KB for the entire library. The compact catalog grew from approximately 76 KB to 84 KB with the added review flag and repaired lyric positions.

## Installed measurements

Six Chromium samples on each installed release used the same Pi, client, desktop viewport and HTTPS endpoint. The browser clock measured when the Hypersonic Missiles row first became visible, then from clicking the row to its visible detail heading. The first list sample used a fresh browser context. The next five reloaded the list in that context. Each detail measurement was the first open after its list load. Server caches and other user activity were uncontrolled. The live library revision changed between the two runs.

| Browser measurement | `studio-20261116-durable-saves` | `studio-20261116-song-detail` |
| --- | ---: | ---: |
| First song open, median of six | 322 ms | 120 ms |
| First song open, range | 306–374 ms | 87–128 ms |
| Warm Songs list, median of five | 226 ms | 170 ms |
| Warm Songs list, range | 191–248 ms | 144–255 ms |
| Fresh-context Songs list, one each | 434 ms | 386 ms |

The first-open median was about 63% lower. The warm list median also fell in this sample, and its ranges overlapped. Every first open requested the entire library before and one song after. Direct link reload passed. On a fresh list the book icon for Hypersonic Missiles showed green with “Lyrics reviewed · all lines timed.” Its amber headphones showed “Reference available · 0 of 6 sections checked by ear.” All 39 lyric lines had usable timing and all six sections had valid approvals for both lanes.

## Deployment

On 16 November 2026 the Pi was left running `studio-20261116-song-detail` from [0146e46](https://github.com/krollk/XR18-RecordingStudio/commit/0146e46146245bf2a2f62e55c9249c8d463070d8). Earlier attempts exercised rollback to `studio-20261116-durable-saves` when concurrent saves or review-job changes tripped preservation guards. The final activation checked that all existing review jobs were still present, allowing changes to their state, and verified the saved library and undo journal byte-for-byte across the switch. Both release manifests, served assets and unchanged engine were verified. The web, engine and appliance services were active. Raw timing and deployment reports are ignored under `artifacts/xrsm-21-deploy/`.
