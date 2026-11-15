# XRSM-12 — Songs workspace acceptance

Scope: a studio operator opens a song, corrects its arrangement, checks the draft, saves it, and plays the saved version in the unified Sections workspace. The predeployment suite exercises the production build on the Windows development PC, with a disposable song library and controlled API and WebSocket responses. Separate installed checks are recorded below. Neither pass assesses independent musical accuracy.

## Predeployment checks

| Check | Result and evidence |
| --- | --- |
| Open, edit, play draft, stop, save, reopen, replay | Passed with Tab and Enter in Edge at 1440 × 900 and 390 × 844, and with emulated touch at 390 × 844. The saved replay uses the edited bar count; the desktop regression verifies that changing 10 bars to 12 moves the next section to bar 13. |
| Long arrangement | Passed with 24 rows, repeated Verse and Chorus labels, mixed BPM and meter, and a wrapping title and section name. The playhead reached the active row without moving keyboard focus; swiping away paused following and Jump returned to the current section and resumed following. |
| Enlarged text and rehearsal sizes | The playback controls were exercised at 1024 × 768, 844 × 390 and 720 × 450 with the computed root font doubled. The control font doubled; the focused editing field and current row remained between the top and bottom controls without document-level horizontal overflow. The short layout stacks the timing and Sections panels to give the row room to wrap. This is a browser text scaling test, with no system text scaling on a physical device. |
| Accessibility names, state, focus and update frequency | The browser accessibility snapshot exposes section number, name, bar range and expanded state. The current row is marked independently. The suite checks that focus reaches and stays on the expected controls, avoids obstruction, and returns to the library item. Five beat changes left the transport live region unchanged; a section change produced one update. |
| Screen-reader correction loop | In the predeployment run, NVDA did not capture the fixture's announcements and the temporary Android emulator reported a crashed TalkBack service. Browser accessibility data does not establish speech output or mobile TalkBack/VoiceOver usability. |
| Minimal and partial songs | A new song has an Add first section action that focuses the section name. The one-section song can be saved and played. A partial research fixture flagged the missing song tempo and section bars; its review links focused the exact inputs and opened the section when needed. |
| Slow and failed responses | Pending feedback was visible during a blocked prepare response, with the initiating control still focused. On the phone-width check, returning to the library and filtering remained responsive while prepare was pending. The regression suite exercised rejected saves, readback after missing Play/Record/Save replies, reconnect, conflict comparison and recovery across two browser contexts. |
| Build and regression | TypeScript and Vite production build, 72 frontend tests, and the production browser acceptance suite. Screenshots are written to the ignored `artifacts/xrsm-12/` directory. |

Reproduce: install the frontend dependencies and make Playwright with Chromium available; run `npm --prefix frontend run build`, then `node tests/song-workspace-browser.mjs`. If needed, set `PLAYWRIGHT_MODULE` to the Playwright module location and `CHROMIUM_PATH` to the browser executable. `SONGS_SCREEN_READER=1` runs the keyboard fixture in a headed browser for a real assistive technology session; log and verify the announcements independently. The default test runs on loopback port 5198; headed mode uses 5199.

## Installed Pi verification, 15 November 2026

The initial rollout installed `studio-20261115-song-accessibility` from [55fed45](https://github.com/krollk/XR18-RecordingStudio/commit/55fed45cf75a21253db63ce126d7c6ae3239923a). The guarded update, rollback to `studio-20261115-song-recovery-r2` and reinstall passed. All seven served UI files matched their manifest. The engine and backend, saved library and pending timing reviews matched the predeployment state. Both services were active; the physical engine was online and idle.

The desktop correction loop passed in Edge with portable NVDA 2026.3.1 active and a disposable song on the installed Pi. The edit moved Verse to bar 13 in the draft while the original saved value stayed at 10 bars; the saved replay used 12 bars. NVDA reported the named disclosures and their expanded or collapsed state. Its speech log included the initial draft section, the Verse transition, Saved and saved replay. There was no repeated beat speech, and the browser recorded no live-region changes on beat ticks. Stop retained keyboard focus at the section change. The test muted the app's click and spoken cues, created no take, removed only the disposable song and confirmed that the original songs matched and the engine returned idle.

The original installed build showed **Playback stopped** but NVDA did not announce it. The follow-up keeps the operation status region mounted so it can announce changes to its text. The production build, 72 frontend tests and the browser matrix passed with the fix, including a check that the same live region receives the Stop message.

The follow-up release, `studio-20261115-song-accessibility-r2` from [0b232db](https://github.com/krollk/XR18-RecordingStudio/commit/0b232db0874cb039f595604db1bbce99eb0df3e7), is installed. Update, rollback to the initial Phase 3 release and reinstall passed. The seven served UI files verified again, and the engine, backend, original songs and pending timing reviews matched the pre-update state.

| Installed r2 check | Observed result |
| --- | --- |
| Desktop Edge with NVDA 2026.3.1 | The full keyboard correction and saved replay passed, with Stop focus stable through the section change. NVDA output captured the name, expanded state and the initial and next draft sections. A separate native Enter on Stop returned the engine to idle, but the verification harness timed out at its handoff and did not capture spoken Stop confirmation. |
| Android Chrome with TalkBack | The full correction and saved replay passed in native Chrome 145 on the Android emulator with TalkBack 17 active. The native speech overlay showed the Verse transition and Saved. Screenshots captured visible TalkBack focus on the expanded row and on Stop across the playhead change. The actual expanded-state and Stop announcements were not captured. No physical handset or iOS VoiceOver was tested. |
| Test cleanup | The silent runs created no take. Their disposable songs were removed, original songs matched their snapshots, and the physical engine returned idle. Raw local evidence is under `artifacts/xrsm-12-deploy/`. |

On 15 November 2026, the owner accepted the remaining accessibility gaps and requested closure of [XRSM-12](https://kelvinkroll.atlassian.net/browse/XRSM-12) without further screen-reader testing. Spoken Stop confirmation and the mobile spoken disclosure state remain unverified. The installed score stays at **124/140**.

## Scorecard for XRSM-9

Scores are rubric judgments for the correction workflow and the sampled states. The original 62/120 baseline scored 12 dimensions. The 107/140 and 120/140 phase projections and final 140/140 target are planning figures. The installed score is **124/140**, up from 123/140 before deployment. The native screen-reader evidence raises Accessibility by one point; the other 13 scores stand.

| Dimension | Score / 10 | Evidence and limit |
| --- | ---: | --- |
| Cognitive load | 9 | One Sections list and a persistent correction/transport area. Draft vs. saved and position are visible. The operator still chooses between quick and advanced playback settings. |
| Information architecture | 10 | Saved, new, imported and researched songs converge on Sections. Lyrics, reference alignment, and named advanced tools have observable destinations in the sampled paths. |
| Workflow continuity | 9 | Desktop and phone loops preserved the selected song, draft and return focus. Recovery from a rejected save and from a remote run was exercised in the fixture. Physical rehearsal was outside this pass. |
| Interaction feedback | 9 | Visible pending, dirty, saved, draft playback and stop feedback; current section and form errors are explicit. Actual spoken status remains unverified. |
| Visual hierarchy and clarity | 9 | Primary actions stay in reach; the active row is visually distinct; long text wraps. The fixed app transport still occupies part of short screens. |
| Design consistency | 9 | Sections and Lyrics share a transport; open/close and focus patterns stay predictable. The app-wide footer and the workspace both expose Stop. |
| Error prevention and recovery | 9 | Field validation, preserved drafts, readback after lost responses and reviewed conflicts passed. This phase did not exercise failure modes on the physical Pi. |
| Data density | 8 | Repeated names are distinguishable by sequence and bar range; key timing fits on the phone. The long arrangement still depends on scrolling to reach distant sections. |
| Progressive disclosure | 9 | Main actions remain in view while timing, source notes, metadata and advanced playback stay in named tools; repair links open the relevant fields. |
| User context and language | 9 | Play draft, Saved, specific missing fields, and estimated timing distinguish workflow states from confirmation by ear. |
| Perceived performance | 8 | Delayed prepare shows pending feedback while library filtering works, and recovery explains uncertain results. Physical Pi latency and response-time distributions were not measured. |
| Onboarding and learnability | 9 | The first section has a clear starting action with focus on its name. A partial result points directly to the missing inputs. No first-time user study was performed. |
| Accessibility | 8 | The browser checks passed, and native NVDA and TalkBack confirmed focus or announcements in the installed workflow. Spoken Stop confirmation and the mobile spoken disclosure state were not verified. |
| Responsiveness and adaptation | 9 | Desktop and phone correction loops plus three scaled rehearsal viewports. Touch was emulated; physical handsets, on-screen keyboards and system font scaling were not qualified. |
