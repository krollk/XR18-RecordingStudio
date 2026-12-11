# Showtime and Practice playback mockup

Open the generated HTML in a browser. The controls simulate a shared playhead in two device layouts. The page works offline, including its font. The XRSM-88 design review uses the saved *Summer of 69* chart and opens paused at bar 10, beat 4.

Use **Review a moment…** below the device to inspect the single opening D5, freeze the A5 just before bar 13 or play through the first chorus entrance. The device selector keeps the playhead and playback state. Scrolling the lyrics turns off Follow until **Resume following** is pressed. Tap a section in either view to inspect its bounds. In Phone Practice, **Jump here** starts the selected section at its first bar and retains the transport's play/pause state.

## Build the local preview

With the frontend dependencies installed, run the following from the repository root. Supply a local song JSON in the format accepted by `frontend/src/lyric-timeline.ts`.

```sh
node docs/design/playback/build.mjs path/to/saved-song.json artifacts/xrsm-88/showtime-practice.html
```

The builder uses the shared lyric chart to obtain word anchors and chord events. It embeds only the chart fields needed for playback, the viewer and the licensed Inter font. The generated HTML contains the lyrics from the input song and stays in the local artifacts directory. The simulated clock uses the saved tempo and meter for each section.

## Verify the Summer of 69 layout

Run with Playwright and Chromium installed. If using an external runtime, set `PLAYWRIGHT_MODULE` to its Playwright module URL and `CHROMIUM_PATH` to the Chrome or Chromium executable.

```sh
node docs/design/playback/check.mjs artifacts/xrsm-88/showtime-practice.html --screenshots
```

The check exercises both views, stepping across all 144 bars, word spacing, the pre-downbeat A5, forward scrolling, section previews, jumping and meter geometry. The optional flag saves tablet and phone screenshots next to the HTML. These checks compare the display with the saved chart using a simulated clock.
