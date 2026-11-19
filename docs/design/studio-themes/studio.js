(() => {
  "use strict";
  const titles = {
    room: "Room Control",
    record: "Record",
    sound: "Soundcheck",
    library: "Library",
    shows: "Shows",
    songs: "Songs",
    setup: "Setup",
  };
  const menuOrder = [
    "record",
    "sound",
    "room",
    "library",
    "shows",
    "songs",
    "setup",
  ];
  const themes = { afterhours: "Afterhours", daylight: "Daylight Console" };
  const groups = [
    "Vocals",
    "Guitars",
    "Bass",
    "Drums",
    "Effects",
    "Click Track",
    "Ungrouped",
  ];
  const colors = [
    "#e29b9d",
    "#9dc69e",
    "#e6c37c",
    "#8eb3ce",
    "#c7a6da",
    "#87c6c3",
    "#aeb2bd",
  ];
  const tracks = [
    "Bass DI",
    "Input 2",
    "Guitar A",
    "Guitar B",
    "Guitar C",
    "Input 6",
    "Lead vocal",
    "Backing vocal",
    "Vocal FX",
    "Snare",
    "Hi-hat",
    "Crash",
    "Tom high",
    "Tom mid",
    "Floor tom",
    "Kick",
    "Aux L",
    "Aux R",
  ];
  const families = [2, 6, 1, 1, 1, 6, 0, 0, 4, 3, 3, 3, 3, 3, 3, 3, 5, 5];
  const parts = [
    ["Intro", 1, 8],
    ["Verse", 9, 24],
    ["Chorus", 25, 40],
    ["Outro", 41, 48],
  ];
  const tasks = [
    "Patch the stage inputs",
    "Check vocal monitor sends",
    "Check click in headphones",
    "Confirm recording destination",
  ];
  const bpm = 112,
    barMs = (4 * 60000) / bpm,
    songEnd = 48 * barMs;
  const pad = (n) => String(n).padStart(2, "0");
  const clock = (ms) =>
    pad(Math.floor(ms / 60000)) + ":" + pad(Math.floor(ms / 1000) % 60);
  const db = (value) => (value > 0 ? "+" : "") + value.toFixed(1);
  const excursion = [-90, -30, -10, 0, 10];
  function interpolate(scale, input, output) {
    const i = input.findIndex((value, index) => index > 0 && value >= scale);
    if (i < 1) return output.at(-1);
    return (
      output[i - 1] +
      ((output[i] - output[i - 1]) * (scale - input[i - 1])) /
        (input[i] - input[i - 1])
    );
  }
  const travel = [0, 250, 500, 750, 1000];
  const pos = (value) => Math.round(interpolate(value, excursion, travel));
  const fromPos = (value) =>
    Math.round(10 * interpolate(value, travel, excursion)) / 10;
  const button = (action, label, value = "", attrs = "") =>
    '<button type="button" data-act="' +
    action +
    '" data-val="' +
    value +
    '" ' +
    attrs +
    ">" +
    label +
    "</button>";
  const pressed = (active) => 'aria-pressed="' + Boolean(active) + '"';
  const disabled = (condition) => (condition ? "disabled" : "");
  const segment = (action, options, selected) =>
    '<div class="seg">' +
    options
      .map((option) =>
        button(action, option, option, pressed(option === selected)),
      )
      .join("") +
    "</div>";
  const tag = (label, value) =>
    '<div class="row"><span>' +
    label +
    "</span><strong>" +
    value +
    "</strong></div>";
  const option = (key, text, current) =>
    '<option value="' +
    key +
    '" ' +
    (key === current ? "selected" : "") +
    ">" +
    text +
    "</option>";
  const well = (value = 0) =>
    '<div class="well" aria-hidden="true" style="--level:' +
    value +
    '%"></div>';
  const title = (area, name, end = "") =>
    '<div class="screenhead"><div><span class="small-label">' +
    area +
    "</span><h1>" +
    name +
    "</h1></div>" +
    end +
    "</div>";
  function mount(root) {
    const startTheme =
      root.hasAttribute("data-standalone") &&
      new URLSearchParams(location.search).get("theme");
    if (Object.hasOwn(themes, startTheme)) root.dataset.theme = startTheme;
    const s = {
      screen: "room",
      dest: "Main LR",
      roomView: "Groups",
      bank: 0,
      meter: false,
      connected: true,
      levels: {},
      memory: {},
      scenes: {},
      rec: "Ready",
      recStart: 0,
      recTime: 0,
      nextTake: 4,
      inputs: tracks.map(() => true),
      takes: [
        { id: 3, ms: 189000, n: 18 },
        { id: 2, ms: 127000, n: 16 },
        { id: 1, ms: 94000, n: 12 },
      ],
      take: 3,
      query: "",
      sound: "Live",
      soundAt: 0,
      soundStart: 0,
      songPlay: false,
      songAt: 0,
      songStart: 0,
      stage: false,
      songTab: "Sections",
      check: ["Checked", "Pending", "Issue", "Pending"],
      hideChecked: false,
      setup: "Console & audio",
      note: "",
    };
    const rootName = () => themes[root.dataset.theme];
    const selectedTake = () => s.takes.find((t) => t.id === s.take);
    const takeName = (id) => "Take " + pad(id);
    const recBusy = () => s.rec !== "Ready";
    const trackCount = () => s.inputs.filter(Boolean).length;
    const routing = () =>
      s.sound === "Live" ? "Live inputs" : "Virtual soundcheck";
    const soundPosition = (now) =>
      Math.min(
        selectedTake().ms,
        s.soundAt + (s.sound === "Playing" ? now - s.soundStart : 0),
      );
    const songPosition = (now) =>
      Math.min(songEnd, s.songAt + (s.songPlay ? now - s.songStart : 0));
    const groupKey = (i) => "g" + i;
    const initial = [-9.7, -5.3, -16.1, -7.4, -18, -2.8, -2.3];
    function level(key) {
      const id = s.dest + "|" + key;
      return (
        s.levels[id] ??
        (key === "out"
          ? -2.2
          : key[0] === "g"
            ? initial[Number(key.slice(1))]
            : -8)
      );
    }
    function setLevel(key, value) {
      const id = s.dest + "|" + key;
      if (value === -90 && level(key) > -90) s.memory[id] = level(key);
      s.levels[id] = value;
    }
    function currentGroups() {
      return groups.map((name, i) => {
        const count = families.filter((family) => family === i).length;
        return {
          name,
          key: groupKey(i),
          color: colors[i],
          label: count + (count === 1 ? " input" : " inputs"),
        };
      });
    }
    function visibleTracks() {
      return tracks
        .map((name, i) => ({
          name,
          key: "i" + i,
          color: colors[families[i]],
          label: "IN " + pad(i + 1),
        }))
        .slice(s.bank * 6, s.bank * 6 + 6);
    }
    function levelPct(gain, index, now) {
      if (!s.connected || gain <= -90) return 0;
      const wave =
        s.meter && !matchMedia("(prefers-reduced-motion: reduce)").matches
          ? Math.sin(now / 290 + index * 2.6) * 5
          : 0;
      return Math.max(
        0,
        Math.min(100, ((60 + gain - 9 - (index % 3) * 2 + wave) / 60) * 100),
      );
    }
    function gauge(side) {
      const marks = Array.from({ length: 13 }, (_, i) => {
        const a = ((-139 + i * 8) * Math.PI) / 180,
          r = 48;
        return (
          '<line x1="' +
          (75 + Math.cos(a) * r) +
          '" y1="' +
          (85 + Math.sin(a) * r) +
          '" x2="' +
          (75 + Math.cos(a) * (r + 5)) +
          '" y2="' +
          (85 + Math.sin(a) * (r + 5)) +
          '" stroke="currentColor"/>'
        );
      }).join("");
      return (
        '<svg viewBox="0 0 150 72" role="img" aria-label="' +
        side +
        ' simulated output meter">' +
        '<path d="M28 51 Q75 7 122 51" fill="none" stroke="currentColor" stroke-width="1.1"/>' +
        marks +
        '<text x="10" y="15">' +
        side +
        '</text><text x="75" y="15" text-anchor="middle">dBFS</text>' +
        '<text x="20" y="56">−60</text><text x="75" y="29" text-anchor="middle">−30</text><text x="125" y="56">0</text>' +
        '<line data-needle="' +
        side +
        '" x1="75" y1="85" x2="75" y2="30" stroke="#973b2a" stroke-width="2.4"/></svg>'
      );
    }
    function meterBridge() {
      return root.dataset.theme === "afterhours"
        ? '<div class="gauge-pair">' + gauge("L") + gauge("R") + "</div>"
        : '<div class="gauges-flat"><span class="micro">Stereo out · dBFS</span>' +
            ["L", "R"]
              .map(
                (side) =>
                  '<div class="gauge-row" data-output="' +
                  side +
                  '"><b>' +
                  side +
                  "</b>" +
                  well() +
                  "<span></span></div>",
              )
              .join("") +
            "</div>";
    }
    function strip(ch) {
      const value = level(ch.key),
        master = ch.key === "out";
      return (
        '<div class="strip ' +
        (master ? "master" : "") +
        '" style="--strip:' +
        ch.color +
        '" data-strip="' +
        ch.key +
        '">' +
        '<div class="scribble"><small>' +
        ch.label +
        "</small><strong>" +
        ch.name +
        "</strong></div>" +
        '<div class="rail"><div class="ticks" aria-hidden="true">' +
        [
          [0, "+10"],
          [25, "0"],
          [50, "−10"],
          [75, "−30"],
          [100, "Off"],
        ]
          .map(([p, t]) => '<b style="top:' + p + '%">' + t + "</b>")
          .join("") +
        "</div>" +
        '<input class="fader" data-slider="' +
        ch.key +
        '" type="range" min="0" max="1000" step="1" aria-orientation="vertical" aria-label="' +
        ch.name +
        ' level" value="' +
        pos(value) +
        '" ' +
        disabled(!s.connected) +
        ">" +
        well() +
        "</div>" +
        '<output class="gain"></output>' +
        (master
          ? '<small class="small-label" style="text-align:center">Output</small>'
          : button(
              "off",
              value <= -90 ? "Restore" : "Off",
              ch.key,
              'aria-label="' +
                (value <= -90 ? "Restore " : "Turn off ") +
                ch.name +
                '" ' +
                disabled(!s.connected),
            )) +
        "</div>"
      );
    }
    function banks() {
      return segment(
        "bank",
        ["01–06", "07–12", "13–18"],
        ["01–06", "07–12", "13–18"][s.bank],
      );
    }
    function room() {
      const dest =
        '<label class="bar"><span class="small-label">Destination</span><select data-field="destination">' +
        ["Main LR", "Aux 1", "Aux 2", "Aux 3", "Aux 4", "Aux 5", "Aux 6"]
          .map((x) => option(x, x, s.dest))
          .join("") +
        "</select></label>";
      const top =
        title("Mixing desk", "Room Control", dest) +
        '<div class="summary frame"><div><span class="small-label">Output monitor</span><strong class="lead">' +
        s.dest +
        '</strong><span class="muted">East room rehearsal · 18 inputs</span></div>' +
        meterBridge() +
        "</div>" +
        '<div class="toolbar">' +
        segment("roomView", ["Groups", "Inputs", "Saved Mixes"], s.roomView) +
        button(
          "meters",
          s.meter ? "Freeze meters" : "Run meters",
          "",
          pressed(s.meter),
        ) +
        "</div>";
      if (s.roomView === "Saved Mixes") {
        return (
          top +
          '<div class="frame"><h2>Saved mixes for ' +
          s.dest +
          '</h2><div class="row"><div><strong>Rehearsal reference</strong><small>' +
          (s.scenes[s.dest]
            ? "Local snapshot available"
            : "No snapshot saved") +
          '</small></div><div class="bar">' +
          button("saveMix", "Save current levels", "", disabled(!s.connected)) +
          button(
            "recallMix",
            "Recall snapshot",
            "",
            disabled(!s.scenes[s.dest] || !s.connected),
          ) +
          "</div></div></div>"
        );
      }
      const channels =
        s.roomView === "Inputs" ? visibleTracks() : currentGroups();
      return (
        top +
        (s.roomView === "Inputs"
          ? '<div class="toolbar"><span class="small-label">Input bank</span>' +
            banks() +
            "</div>"
          : "") +
        '<div class="bank">' +
        channels
          .concat({
            name: s.dest,
            key: "out",
            color: "var(--accent)",
            label: "OUTPUT",
          })
          .map(strip)
          .join("") +
        "</div>"
      );
    }
    function recording() {
      const cards = tracks
        .map(
          (name, i) =>
            '<label class="input-card" style="--strip:' +
            colors[families[i]] +
            '"><span class="micro">' +
            pad(i + 1) +
            '<input type="checkbox" data-in="' +
            i +
            '" aria-label="Record ' +
            name +
            '" ' +
            (s.inputs[i] ? "checked" : "") +
            " " +
            disabled(recBusy() || !s.connected) +
            "></span><strong>" +
            name +
            "</strong>" +
            well() +
            "</label>",
        )
        .join("");
      return (
        title("Capture", "Record", '<div class="micro">48 kHz / 24-bit</div>') +
        '<div class="frame stack"><span class="small-label">Recording destination</span><div class="toolbar"><div><h2>East room rehearsal</h2><p class="muted">' +
        takeName(s.nextTake) +
        " · <span data-input-count>" +
        trackCount() +
        '</span> inputs selected</p></div><time data-rec-clock class="large-number">' +
        clock(s.recTime) +
        "</time></div>" +
        '<div class="transport-actions">' +
        button(
          "arm",
          s.rec === "Armed" ? "Disarm" : "Arm new",
          "",
          "class=primary " +
            disabled(
              !s.connected ||
                s.sound !== "Live" ||
                s.songPlay ||
                !["Ready", "Armed"].includes(s.rec) ||
                !trackCount(),
            ),
        ) +
        button(
          "record",
          "Start recording",
          "",
          "class=record-action " + disabled(s.rec !== "Armed" || !s.connected),
        ) +
        button(
          "stopRec",
          "Stop take",
          "",
          disabled(s.rec !== "Recording" || !s.connected),
        ) +
        "</div></div>" +
        '<div class="toolbar"><h2>Inputs</h2><span class="small-label">01–18</span></div><div class="input-grid">' +
        cards +
        "</div>"
      );
    }
    function libraryRows() {
      const list = s.takes.filter(
        (t) =>
          takeName(t.id).toLowerCase().includes(s.query.toLowerCase()) ||
          String(t.id) === s.query,
      );
      return (
        list
          .map(
            (t) =>
              '<div class="row take ' +
              (t.id === s.take ? "current" : "") +
              '"><div><strong>' +
              takeName(t.id) +
              "</strong><small>" +
              t.n +
              " inputs · " +
              clock(t.ms) +
              "</small></div>" +
              button(
                "take",
                t.id === s.take ? "Selected" : "Select",
                t.id,
                pressed(t.id === s.take) +
                  " " +
                  disabled(s.sound !== "Live" || recBusy()),
              ) +
              "</div>",
          )
          .join("") || '<p class="muted">No takes match this search.</p>'
      );
    }
    function library() {
      return (
        title("Recording archive", "Library") +
        '<div class="split"><div class="frame"><span class="small-label">Session</span><h2>East room rehearsal</h2><input type="search" class="library-search" data-field="search" aria-label="Search takes" placeholder="Search takes"><div class="card-list" data-results>' +
        libraryRows() +
        '</div></div><div class="frame stack"><span class="small-label">Selected take</span><h2>' +
        takeName(s.take) +
        "</h2>" +
        tag("Duration", clock(selectedTake().ms)) +
        tag("Recorded inputs", selectedTake().n) +
        button("openSound", "Open in Soundcheck", "", "class=primary") +
        "</div></div>"
      );
    }
    function wave() {
      return (
        '<div class="wave" aria-hidden="true">' +
        Array.from(
          { length: 92 },
          (_, i) =>
            '<i style="--amp:' +
            (12 + Math.abs(Math.sin(i * 1.91) * Math.cos(i * 0.19)) * 82) +
            "%;--strip:" +
            colors[Math.floor(i / 23)] +
            '"></i>',
        ).join("") +
        "</div>"
      );
    }
    function sound() {
      const enabled = s.connected && !recBusy() && !s.songPlay;
      return (
        title("Virtual soundcheck", "Soundcheck") +
        '<div class="frame stack"><span class="small-label">East room rehearsal / ' +
        takeName(s.take) +
        '</span><div class="toolbar"><h2>Take playback</h2><time class="large-number" data-sound-clock></time></div>' +
        wave() +
        '<input type="range" min="0" max="' +
        selectedTake().ms +
        '" step="1" data-field="seekTake" aria-label="Seek all tracks" ' +
        disabled(!enabled) +
        '><div class="transport-actions">' +
        button(
          "soundPlay",
          s.sound === "Playing"
            ? "Pause"
            : s.sound === "Paused"
              ? "Resume"
              : "Play take",
          "",
          "class=primary " + disabled(!enabled),
        ) +
        button(
          "return",
          "Return Live",
          "",
          disabled(s.sound === "Live" || !s.connected),
        ) +
        '</div></div><div class="toolbar"><h2>Track sources</h2><span class="small-label">' +
        routing() +
        '</span></div><div class="frame">' +
        tag("Playback source", takeName(s.take)) +
        tag("Recorded channels", selectedTake().n) +
        tag(
          "Signal path",
          s.sound === "Live" ? "Physical inputs" : "Recorded tracks",
        ) +
        "</div>"
      );
    }
    function shows() {
      const checked = s.check.filter((v) => v === "Checked").length;
      return (
        title("Show preparation", "Shows") +
        '<div class="frame stack"><div class="toolbar"><div><span class="small-label">Active checklist</span><h2>East room session</h2></div><strong class="numeric">' +
        checked +
        " / " +
        tasks.length +
        ' checked</strong></div><progress aria-label="Checklist completion" value="' +
        checked +
        '" max="' +
        tasks.length +
        '"></progress><label class="bar"><input type="checkbox" data-field="hideChecked" ' +
        (s.hideChecked ? "checked" : "") +
        "> Hide checked items</label><div>" +
        tasks
          .map((name, i) =>
            s.hideChecked && s.check[i] === "Checked"
              ? ""
              : '<div class="row"><strong>' +
                name +
                '</strong><select data-task="' +
                i +
                '" aria-label="Status for ' +
                name +
                '">' +
                ["Pending", "Checked", "Issue"]
                  .map((v) => option(v, v, s.check[i]))
                  .join("") +
                "</select></div>",
          )
          .join("") +
        "</div></div>"
      );
    }
    function songs() {
      const now = songPosition(performance.now()),
        bar = Math.min(48, Math.floor(now / barMs) + 1);
      const part = parts.findIndex((p) => bar <= p[2]);
      const stage =
        '<div class="stage-grid cue"><div><span class="small-label">On stage · current section</span><h2 data-now>' +
        parts[part][0] +
        '</h2><span data-next></span></div><div><span class="small-label">Song bar</span><div class="large-number"><span data-bar>' +
        pad(bar) +
        '</span><small style="font-size:.32em"> / 48</small></div></div></div>';
      const emptyLyrics =
        '<div class="frame"><h2>Lyrics</h2><p class="muted">This instrumental arrangement has no lyric cues.</p></div>';
      return (
        title(
          s.stage ? "Stage display" : "Songs / rehearsal arrangement",
          "After Hours",
          button(
            "stage",
            s.stage ? "Back to song" : "Showtime",
            "",
            pressed(s.stage),
          ),
        ) +
        '<div class="stack">' +
        stage +
        '<div class="frame stack"><div class="toolbar"><span class="numeric">112 BPM · 4/4</span><div class="transport-actions">' +
        button(
          "songPlay",
          s.songPlay ? "Pause" : "Play song",
          "",
          "class=primary " +
            disabled(!s.connected || recBusy() || s.sound !== "Live"),
        ) +
        button(
          "songStop",
          "Stop",
          "",
          disabled(!s.connected || (!s.songPlay && s.songAt === 0)),
        ) +
        "</div></div>" +
        wave() +
        "</div>" +
        (s.stage ? "" : segment("songTab", ["Sections", "Lyrics"], s.songTab)) +
        (s.songTab === "Lyrics" && !s.stage
          ? emptyLyrics
          : '<div class="section-pads">' +
            parts
              .map(([name, start, end], i) =>
                button(
                  "section",
                  name + "<small>Bars " + start + "–" + end + "</small>",
                  i,
                  pressed(i === part) + " " + disabled(!s.connected),
                ),
              )
              .join("") +
            "</div>") +
        "</div>"
      );
    }
    function setup() {
      const consoleTab = s.setup === "Console & audio";
      const body = consoleTab
        ? tag("Console", "Behringer XR18") +
          tag("Routing", routing()) +
          tag("Connection", s.connected ? "Connected" : "Interrupted") +
          button(
            "connection",
            s.connected ? "Simulate disconnect" : "Reconnect demo",
          )
        : s.setup === "Storage & backups"
          ? tag("Recording volume", "Studio drive") +
            tag("Session", "East room rehearsal") +
            tag("Available space", "216 GB · demo")
          : s.setup === "Song lookup"
            ? tag("Research connection", "Unconfigured") +
              tag("Reference audio", "Local library")
            : tag(
                "Audio engine",
                s.connected ? "Ready" : "Status unavailable",
              ) + tag("Recovery", recBusy() ? "Transport busy" : "Available");
      return (
        title("System & connections", "Setup") +
        '<div class="stack">' +
        segment(
          "setup",
          [
            "Console & audio",
            "Storage & backups",
            "System & recovery",
            "Song lookup",
          ],
          s.setup,
        ) +
        '<div class="frame"><h2>' +
        s.setup +
        "</h2>" +
        body +
        "</div></div>"
      );
    }
    const screens = {
      room,
      record: recording,
      shows,
      songs,
      setup,
      library,
      sound,
    };
    function render() {
      const old = document.activeElement,
        focus = root.contains(old)
          ? ["act", "field", "task", "in", "slider"].find(
              (k) => old.dataset[k] !== undefined,
            )
          : null;
      const focusKey = focus && old.dataset[focus],
        focusVal = focus && old.dataset.val;
      const identity = root.hasAttribute("data-standalone")
        ? '<label class="identity"><span class="micro">Theme</span><select data-field="theme">' +
          Object.entries(themes)
            .map(([k, v]) => option(k, v, root.dataset.theme))
            .join("") +
          "</select></label>"
        : '<span class="micro">' + rootName() + "</span>";
      root.dataset.screen = s.screen;
      root.innerHTML =
        '<header class="mast"><div class="brand"><span class="logo" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>XR18 <small>STUDIO</small></div><div class="identity">' +
        identity +
        '<span class="label micro">Silent demo</span></div></header><div class="layout"><nav class="menu" aria-label="Studio screens">' +
        menuOrder
          .map((k) => button("screen", titles[k], k, pressed(s.screen === k)))
          .join("") +
        '</nav><div class="workspace">' +
        (!s.connected
          ? '<p class="notice" role="status">Connection interrupted. Go to Setup to reconnect the demo.</p>'
          : "") +
        screens[s.screen]() +
        (s.note ? '<p class="notice" role="status">' + s.note + "</p>" : "") +
        "</div></div>" +
        '<footer class="state-foot"><span class="status" data-tone="' +
        (!s.connected
          ? "warn"
          : s.rec === "Recording"
            ? "rec"
            : recBusy() || s.sound !== "Live"
              ? "warn"
              : "ok") +
        '" aria-live="polite">' +
        (!s.connected
          ? "Connection interrupted"
          : recBusy()
            ? s.rec
            : routing()) +
        "</span><span>" +
        (recBusy() ? takeName(s.nextTake) : takeName(s.take)) +
        " · " +
        (s.songPlay
          ? "Song playing"
          : s.sound !== "Live"
            ? s.sound
            : "East room rehearsal") +
        "</span></footer>";
      if (s.screen === "library")
        root.querySelector("[data-field=search]").value = s.query;
      update(performance.now());
      if (focus) {
        const replacement = [
          ...root.querySelectorAll("button,select,input"),
        ].find(
          (el) => el.dataset[focus] === focusKey && el.dataset.val === focusVal,
        );
        if (replacement && !replacement.disabled)
          replacement.focus({ preventScroll: true });
      }
    }
    function drawRoom(now) {
      const inputPower = tracks.map((_, i) => {
        const gain = level("i" + i),
          group = level(groupKey(families[i]));
        if (!s.connected || gain <= -90 || group <= -90) return 0;
        const source = levelPct(0, i, now) * 0.6 - 60;
        return 10 ** ((source + gain + group) / 10);
      });
      const sum = inputPower.reduce((total, power) => total + power, 0);
      const dbL =
        s.connected && sum > 0 && level("out") > -90
          ? Math.max(-60, Math.min(0, 10 * Math.log10(sum) + level("out") - 6))
          : -60;
      root.querySelectorAll("[data-strip]").forEach((strip, i) => {
        const key = strip.dataset.strip,
          value = level(key),
          text = value <= -90 ? "Off" : db(value) + " dB";
        strip.querySelector("output").textContent = text;
        strip.querySelector("input").setAttribute("aria-valuetext", text);
        const power =
          key === "out"
            ? 10 ** (dbL / 10)
            : key[0] === "g"
              ? Math.max(
                  ...inputPower.filter((_, index) => families[index] === i),
                )
              : inputPower[Number(key.slice(1))];
        const meter =
          power > 0
            ? Math.max(
                0,
                Math.min(100, ((60 + 10 * Math.log10(power)) / 60) * 100),
              )
            : 0;
        strip.querySelector(".well").style.setProperty("--level", meter + "%");
      });
      ["L", "R"].forEach((side, i) => {
        const value = Math.max(-60, dbL - i * 1.8),
          strength = (60 + value) / 60;
        const needle = root.querySelector('[data-needle="' + side + '"]');
        if (needle)
          needle.setAttribute(
            "transform",
            "rotate(" + (-48 + strength * 96) + " 75 85)",
          );
        const output = root.querySelector('[data-output="' + side + '"]');
        if (output) {
          output
            .querySelector(".well")
            .style.setProperty("--level", strength * 100 + "%");
          output.lastElementChild.textContent =
            value <= -60 ? "—" : value.toFixed(1);
        }
      });
    }
    function update(now) {
      if (s.screen === "room") drawRoom(now);
      if (s.screen === "record") {
        root.querySelector("[data-rec-clock]").textContent = clock(
          s.rec === "Recording" ? now - s.recStart : s.recTime,
        );
        root.querySelectorAll(".input-card .well").forEach((el, i) => {
          el.style.setProperty(
            "--level",
            (s.connected &&
            s.inputs[i] &&
            ["Armed", "Recording"].includes(s.rec)
              ? levelPct(-6 - (i % 5), i, now)
              : 0) + "%",
          );
        });
      }
      if (s.screen === "sound") {
        const t = soundPosition(now);
        root.querySelector("[data-sound-clock]").textContent = clock(t);
        root.querySelector("[data-field=seekTake]").value = t;
        root
          .querySelector(".wave")
          .style.setProperty(
            "--cursor",
            Math.min(99.7, (t / selectedTake().ms) * 100) + "%",
          );
      }
      if (s.screen === "songs") {
        const t = songPosition(now),
          bar = Math.min(48, Math.floor(t / barMs) + 1),
          p = parts.findIndex((part) => bar <= part[2]);
        root.querySelector("[data-bar]").textContent = pad(bar);
        root.querySelector("[data-now]").textContent = parts[p][0];
        root.querySelector("[data-next]").textContent =
          p < 3 ? "Next · " + parts[p + 1][0] : "Final section";
        root
          .querySelector(".wave")
          .style.setProperty(
            "--cursor",
            Math.min(99.7, (t / songEnd) * 100) + "%",
          );
        root
          .querySelectorAll("[data-act=section]")
          .forEach((el) =>
            el.setAttribute("aria-pressed", Number(el.dataset.val) === p),
          );
      }
    }
    root.addEventListener("click", (event) => {
      const el = event.target.closest("[data-act]");
      if (!el || el.disabled) return;
      const val = el.dataset.val,
        now = performance.now();
      s.note = "";
      switch (el.dataset.act) {
        case "screen":
          s.screen = val;
          break;
        case "roomView":
          s.roomView = val;
          break;
        case "meters":
          s.meter = !s.meter;
          break;
        case "bank":
          s.bank = ["01–06", "07–12", "13–18"].indexOf(val);
          break;
        case "off":
          setLevel(
            val,
            level(val) <= -90 ? (s.memory[s.dest + "|" + val] ?? -10) : -90,
          );
          break;
        case "saveMix":
          s.scenes[s.dest] = { ...s.levels };
          s.note = "Mix saved for " + s.dest + ".";
          break;
        case "recallMix": {
          const prefix = s.dest + "|";
          for (const key of Object.keys(s.levels))
            if (key.startsWith(prefix)) delete s.levels[key];
          for (const [key, v] of Object.entries(s.scenes[s.dest]))
            if (key.startsWith(prefix)) s.levels[key] = v;
          s.note = "Saved levels recalled for " + s.dest + ".";
          break;
        }
        case "arm":
          s.rec = s.rec === "Armed" ? "Ready" : "Armed";
          s.recTime = 0;
          break;
        case "record":
          s.rec = "Recording";
          s.recStart = now;
          break;
        case "stopRec":
          s.rec = "Finalising";
          s.recTime = Math.max(1, now - s.recStart);
          setTimeout(() => {
            s.takes.unshift({ id: s.nextTake, ms: s.recTime, n: trackCount() });
            s.take = s.nextTake++;
            s.rec = "Ready";
            s.note = takeName(s.take) + " is available in Library.";
            render();
          }, 650);
          break;
        case "take":
          s.take = Number(val);
          s.soundAt = 0;
          break;
        case "openSound":
          s.screen = "sound";
          break;
        case "soundPlay":
          if (s.sound === "Playing") {
            s.soundAt = soundPosition(now);
            s.sound = "Paused";
          } else {
            if (s.soundAt >= selectedTake().ms) s.soundAt = 0;
            s.soundStart = now;
            s.sound = "Playing";
          }
          break;
        case "return":
          s.sound = "Live";
          s.soundAt = 0;
          break;
        case "songPlay":
          if (s.songPlay) {
            s.songAt = songPosition(now);
            s.songPlay = false;
          } else {
            if (s.songAt >= songEnd) s.songAt = 0;
            s.songStart = now;
            s.songPlay = true;
          }
          break;
        case "songStop":
          s.songAt = 0;
          s.songPlay = false;
          break;
        case "section":
          s.songAt = (parts[Number(val)][1] - 1) * barMs;
          s.songStart = now;
          break;
        case "stage":
          s.stage = !s.stage;
          break;
        case "songTab":
          s.songTab = val;
          break;
        case "setup":
          s.setup = val;
          break;
        case "connection":
          s.connected = !s.connected;
          break;
        default:
          return;
      }
      render();
    });
    root.addEventListener("input", (event) => {
      const el = event.target;
      if (el.dataset.slider) {
        setLevel(el.dataset.slider, fromPos(Number(el.value)));
        drawRoom(performance.now());
      }
      if (el.dataset.field === "seekTake") {
        s.soundAt = Number(el.value);
        s.soundStart = performance.now();
        update(performance.now());
      }
      if (el.dataset.field === "search") {
        s.query = el.value;
        root.querySelector("[data-results]").innerHTML = libraryRows();
      }
    });
    root.addEventListener("change", (event) => {
      const el = event.target;
      if (el.dataset.slider) {
        render();
        return;
      }
      if (el.dataset.in !== undefined)
        s.inputs[Number(el.dataset.in)] = el.checked;
      else if (el.dataset.task !== undefined)
        s.check[Number(el.dataset.task)] = el.value;
      else if (el.dataset.field === "destination") s.dest = el.value;
      else if (el.dataset.field === "theme") root.dataset.theme = el.value;
      else if (el.dataset.field === "hideChecked") s.hideChecked = el.checked;
      else return;
      s.note = "";
      render();
    });
    render();
    return () => {
      if (root.closest("[hidden]") || document.hidden) return;
      const now = performance.now();
      if (s.sound === "Playing" && soundPosition(now) >= selectedTake().ms) {
        s.soundAt = selectedTake().ms;
        s.sound = "Paused";
        render();
      } else if (s.songPlay && songPosition(now) >= songEnd) {
        s.songAt = songEnd;
        s.songPlay = false;
        render();
      } else if (
        (s.screen === "room" && s.meter) ||
        (s.screen === "record" && recBusy()) ||
        (s.screen === "sound" && s.sound === "Playing") ||
        (s.screen === "songs" && s.songPlay)
      )
        update(now);
    };
  }
  const root =
    document.getElementById("studio-theme-workups") ||
    document.querySelector(".workup-host");
  const update = [...root.querySelectorAll(".xr-workup")].map(mount);
  setInterval(() => update.forEach((tick) => tick()), 140);
})();
