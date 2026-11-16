# XRSM-21 — Faster first song opening and clearer review indicators

Opening a saved song from the compact Songs list previously fetched the full library. The browser now requests one full song. If the catalog revision is stale, the Pi returns the latest compact catalog alongside that song from the same snapshot. Opening directly from a song link uses the same detail request. Library-wide editing and export still use complete records, with the existing revision checks.

The Pi had valid approvals for both lanes in all six Hypersonic Missiles sections. The old lyric icon was amber because it gave every idle song with timed lyrics the same label. The catalog now exposes whether the saved lyric reviews still match the current lines and preserves repaired lyric positions. The book icon shows green when the lyric-bearing sections are reviewed and all lyric lines have timing. An incomplete lyric timeline still shows its coverage.

The headphones show the separate check-by-ear status for the retained reference. The Pi reported zero of six sections checked by ear for this song. The tooltip now shows that count, and the icon turns green when the current reference and alignment have valid checks for every section. Section lane approvals and reference checks remain separate records.

The TypeScript/Vite build and 68 targeted Python tests passed. The tests covered the one-song response, a stale catalog revision, acceptance invalidation after a lyric edit, and existing Songs, timing, reference and history behavior.
