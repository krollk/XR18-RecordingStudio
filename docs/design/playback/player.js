(() => {
  "use strict";
  const score = JSON.parse(document.getElementById("score").textContent);
  const { sections, chords } = score;
  const el = (id) => document.getElementById(id);
  const make = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const player = el("player"),
    chart = el("chart"),
    device = el("device"),
    holder = el("holder");
  const preview = el("section-preview");
  const totalBars = sections.at(-1).end;
  let duration = 0;
  for (const section of sections) {
    section.seconds = duration;
    section.secondsPerBar = (60 * section.beats) / section.bpm;
    duration += (section.end - section.start) * section.secondsPerBar;
  }
  const sectionAtBar = (bar) =>
    sections.find((s) => bar < s.end) || sections.at(-1);
  const atBar = (bar) => {
    const s = sectionAtBar(bar);
    return s.seconds + (bar - s.start) * s.secondsPerBar;
  };
  let position = atBar(Math.min(9.75, totalBars - 1)),
    origin = 0;
  let playing = false,
    following = true,
    phone = window.innerWidth < 650;
  let sectionIndex = -1,
    currentLine = null,
    chordIndex = -1,
    frame = 0;
  let lastBeat = -1,
    lastBar = -1,
    expectedScroll = 0,
    selectedSection = 0,
    opener;
  const lines = [],
    sectionLines = [],
    headings = [],
    chordLabels = new Map(),
    segments = [];

  // The sheet contains the entire arrangement so the next section is already visible.
  function addChord(index, anchor) {
    const node = make("span", "chord", chords[index].name);
    node.dataset.anchor = anchor;
    if (!chordLabels.has(index)) chordLabels.set(index, []);
    chordLabels.get(index).push(node);
    return node;
  }
  function buildSheet() {
    for (const [si, s] of sections.entries()) {
      const heading = make("h3", "section-start", s.name);
      heading.append(make("small", "", "Bars " + (s.start + 1) + "–" + s.end));
      chart.append(heading);
      headings.push(heading);
      const group = [];
      for (const source of s.lines) {
        const row = make("div", "lyric");
        row.dataset.section = si;
        const words = source.words.map(([space, label]) => {
          const word = make("span", "word", label);
          row.append(document.createTextNode(space), word);
          return word;
        });
        const anchors = source.anchors.map((a) => {
          const node = addChord(a.chord, a.anchor);
          row.append(node);
          return { ...a, node };
        });
        chart.append(row);
        const item = {
          row,
          words,
          anchors,
          start: source.start,
          end: source.end,
        };
        group.push(item);
        lines.push(item);
      }
      if (s.tail.length) {
        const tail = make("div", "tail");
        tail.setAttribute("aria-label", "Closing chord changes");
        s.tail.forEach((index) => tail.append(addChord(index, "tail")));
        chart.append(tail);
      }
      sectionLines.push(group);
    }
    const space = make("div", "end-space");
    space.setAttribute("aria-hidden", "true");
    chart.append(space);
  }

  // Measure natural word wrapping first. Chord widths never contribute to lyric widths.
  function layoutLine({ row, words, anchors }) {
    if (!words.length || !anchors.length) return;
    for (const word of words) word.style.removeProperty("--lift");
    const natural = words.map((w) => ({
      x: w.offsetLeft,
      y: w.offsetTop,
      width: w.offsetWidth,
    }));
    const totalWidth = natural.reduce((sum, w) => sum + w.width, 0);
    const groups = new Map(),
      pitch = phone ? 13 : 15;
    for (const a of anchors) {
      let i = a.word,
        inset = 0;
      if (a.anchor === "line") {
        let left = totalWidth * a.fraction;
        while (i < natural.length - 1 && left > natural[i].width)
          left -= natural[i++].width;
        inset = left;
      }
      const word = natural[i],
        width = a.node.offsetWidth;
      let x = word.x + inset;
      if (a.anchor === "before" && i && natural[i - 1].y === word.y) {
        const priorEnd = natural[i - 1].x + natural[i - 1].width;
        x = (priorEnd + word.x - width) / 2;
      }
      x = Math.max(0, Math.min(row.clientWidth - width, x));
      if (!groups.has(word.y)) groups.set(word.y, []);
      groups.get(word.y).push({ i, x, width, node: a.node });
    }
    for (const [y, labels] of groups) {
      const ends = [];
      labels.sort((a, b) => a.x - b.x);
      for (const label of labels) {
        let tier = ends.findIndex((end) => end + 3 <= label.x);
        if (tier < 0) tier = ends.length;
        ends[tier] = label.x + label.width;
        label.tier = tier;
      }
      natural.forEach((w, i) => {
        if (w.y === y)
          words[i].style.setProperty("--lift", ends.length * pitch + "px");
      });
      for (const label of labels) {
        label.node.style.left = label.x + "px";
        label.node.style.top =
          words[label.i].offsetTop +
          (ends.length - label.tier - 1) * pitch +
          "px";
      }
    }
  }
  function buildMap() {
    const map = el("map"),
      picker = el("section-choice");
    map.style.gridTemplateColumns = sections
      .map((s) => "minmax(0," + (s.end - s.start) + "fr)")
      .join(" ");
    for (const [i, s] of sections.entries()) {
      const button = make("button", "segment");
      button.setAttribute(
        "aria-label",
        s.name + ", bars " + (s.start + 1) + " to " + s.end,
      );
      button.setAttribute("aria-haspopup", "dialog");
      button.setAttribute("aria-controls", "section-preview");
      const label = make("span", "map-label");
      const short = s.name[0] + (s.name.match(/\d+/)?.[0] || "");
      label.append(
        make("span", "map-long", s.name),
        make("span", "map-short", short),
      );
      button.append(label);
      button.addEventListener("click", () => openPreview(i, button));
      map.insertBefore(button, el("map-pin"));
      segments.push(button);
      const option = make("option", "", s.name);
      option.value = String(i);
      picker.append(option);
    }
  }
  function setPreview(i) {
    selectedSection = i;
    const s = sections[i];
    el("section-choice").value = String(i);
    el("section-range").textContent =
      "Bars " +
      (s.start + 1) +
      "–" +
      s.end +
      " · " +
      (s.end - s.start) +
      " bars";
    el("jump").hidden = !phone;
  }
  function openPreview(i, trigger) {
    opener = trigger;
    setPreview(i);
    preview.hidden = false;
    el("arrangement").setAttribute("aria-expanded", "true");
    el("section-choice").focus({ preventScroll: true });
  }
  function closePreview(restoreFocus) {
    if (preview.hidden) return;
    preview.hidden = true;
    el("arrangement").setAttribute("aria-expanded", "false");
    if (restoreFocus) opener?.focus({ preventScroll: true });
  }
  function setFollowing(value) {
    following = value;
    el("follow").textContent = value ? "Following" : "Resume following";
    el("follow").setAttribute("aria-pressed", String(value));
    el("follow").setAttribute(
      "aria-label",
      value ? "Pause following" : "Resume following",
    );
    if (value) followLine();
  }
  function followLine() {
    if (!following || sectionIndex < 0) return;
    const group = sectionLines[sectionIndex];
    const bar = positionAt(clock()).bar;
    const item =
      currentLine ||
      group.find((l) => l.start !== null && l.start >= bar) ||
      group.at(-1);
    const row = item?.row || headings[sectionIndex];
    const prior = lines[lines.indexOf(item) - 1]?.row;
    const previousFits =
      prior &&
      row.offsetTop + row.offsetHeight - prior.offsetTop <=
        chart.clientHeight * 0.75;
    const anchor = previousFits
      ? prior
      : item === group[0]
        ? headings[sectionIndex]
        : row;
    chart.scrollTop = Math.max(0, anchor.offsetTop);
    expectedScroll = chart.scrollTop;
  }
  function viewport() {
    const oldTop = lines.find(
      (l) => l.row.offsetTop + l.row.offsetHeight > chart.scrollTop,
    );
    const offset = oldTop ? chart.scrollTop - oldTop.row.offsetTop : 0;
    document.body.classList.toggle("phone", phone);
    const available = holder.clientWidth;
    const width = phone ? Math.min(398, available) : Math.max(880, available);
    const height = phone
      ? Math.max(510, Math.min(766, innerHeight - holder.offsetTop - 47))
      : Math.max(
          484,
          Math.min(
            700,
            Math.round(width * 0.61),
            innerHeight - holder.offsetTop - 49,
          ),
        );
    const scale = Math.min(1, available / width);
    device.style.width = width + "px";
    device.style.height = height + "px";
    device.style.transform = "translateX(-50%) scale(" + scale + ")";
    holder.style.height = Math.ceil(height * scale) + "px";
    lines.forEach(layoutLine);
    if (following) followLine();
    else if (oldTop) {
      chart.scrollTop = oldTop.row.offsetTop + offset;
      expectedScroll = chart.scrollTop;
    }
  }
  function mode(isPhone) {
    phone = isPhone;
    closePreview(false);
    el("tablet").setAttribute("aria-pressed", String(!phone));
    el("phone").setAttribute("aria-pressed", String(phone));
    el("source").textContent = phone
      ? "Reference practice"
      : "Following the Pi";
    viewport();
  }
  const clock = () =>
    playing
      ? Math.min(duration, position + (performance.now() - origin) / 1000)
      : position;
  function setPlaying(value) {
    position = clock();
    if (value && position >= duration) position = 0;
    playing = value;
    origin = performance.now();
    player.classList.toggle("playing", value);
    el("state").textContent = value
      ? "Playing"
      : position >= duration
        ? "Ended"
        : "Paused";
    const label = value ? "Pause" : "Play";
    el("play").setAttribute("aria-label", label);
    el("play").title = label;
    el("play").firstElementChild.className = value ? "icon-pause" : "icon-play";
    cancelAnimationFrame(frame);
    render();
    if (value) frame = requestAnimationFrame(tick);
  }
  function seek(bar) {
    position = atBar(Math.min(totalBars, Math.max(0, bar)));
    origin = performance.now();
    if (position >= duration) setPlaying(false);
    else {
      el("state").textContent = playing ? "Playing" : "Paused";
      render();
    }
    if (following) followLine();
  }
  function positionAt(time) {
    const s = sections.findLast((s) => s.seconds <= time) || sections[0];
    const bar = s.start + (time - s.seconds) / s.secondsPerBar;
    // An exact bar seek can land a few floating-point units below the downbeat.
    const nearest = Math.round(bar);
    const snapped = Math.abs(bar - nearest) < 1e-10 ? nearest : bar;
    return { s, bar: Math.min(totalBars - 1e-8, snapped) };
  }
  function render() {
    const time = clock(),
      { s, bar } = positionAt(time);
    const index = sections.indexOf(s),
      whole = Math.floor(bar),
      beat = Math.floor((bar - whole) * s.beats) + 1;
    player.dataset.position = bar.toFixed(7);
    const changed = index !== sectionIndex;
    if (changed) {
      sectionIndex = index;
      el("section-name").textContent = s.name;
      el("tempo").textContent = Number(s.bpm.toFixed(1)) + " BPM";
      el("upcoming").textContent = sections[index + 1]
        ? "Next: " + sections[index + 1].name
        : "Final section";
      el("signature").textContent = s.meter;
      el("beats").replaceChildren(
        ...Array.from({ length: s.beats }, (_, i) => {
          const cell = make("span", "beat");
          cell.append(make("b", "", String(i + 1)));
          return cell;
        }),
      );
      segments.forEach((node, i) => {
        node.classList.toggle("done", i < index);
        node.classList.toggle("current", i === index);
        if (i === index) node.setAttribute("aria-current", "step");
        else node.removeAttribute("aria-current");
        node.style.removeProperty("--fraction");
      });
    }
    if (changed || whole !== lastBar || beat !== lastBeat) {
      player.dataset.bar = whole + 1;
      player.dataset.beat = beat;
      el("global-bar").textContent = whole + 1;
      el("section-detail").textContent =
        "Bar " + (whole - s.start + 1) + "/" + (s.end - s.start);
      [...el("beats").children].forEach((c, i) =>
        c.classList.toggle("on", i === beat - 1),
      );
      el("meter").setAttribute(
        "aria-label",
        s.meter + ", beat " + beat + " of " + s.beats,
      );
      el("prev").disabled = whole === 0 && time === 0;
      lastBar = whole;
      lastBeat = beat;
    }
    el("next").disabled = time >= duration;
    const fraction = time >= duration ? 1 : (bar - s.start) / (s.end - s.start);
    segments[index].style.setProperty("--fraction", fraction);
    el("map-pin").style.left = Math.min(100, (100 * bar) / totalBars) + "%";
    const upcoming = chords.findIndex((c) => c.start > bar);
    const last = upcoming < 0 ? chords.length - 1 : upcoming - 1;
    const active =
      last >= 0 && bar < chords[last].end && time < duration ? last : -1;
    if (active !== chordIndex || changed || el("now").textContent === "—") {
      chordLabels
        .get(chordIndex)
        ?.forEach((n) => n.classList.remove("sounding"));
      chordIndex = active;
      chordLabels.get(active)?.forEach((n) => n.classList.add("sounding"));
      el("now").textContent = chords[active]?.name || "—";
      el("next-chord").textContent = chords[upcoming]?.name || "—";
    }
    const line =
      sectionLines[index].findLast(
        (l) => l.start !== null && l.start <= bar && bar < l.end,
      ) || null;
    if (line !== currentLine || changed) {
      currentLine = line;
      lines.forEach((l) => {
        l.row.classList.toggle("current", l === line);
        l.row.classList.toggle("past", l.end !== null && l.end <= bar);
      });
      followLine();
    }
  }
  function tick() {
    if (clock() >= duration) {
      setPlaying(false);
      return;
    }
    render();
    frame = requestAnimationFrame(tick);
  }
  buildSheet();
  buildMap();
  // Review shortcuts sit outside the devices. Showtime's section strip stays read-only.
  const moments = el("moments");
  function reviewMoment(label, bar) {
    const option = make("option", "", label);
    option.value = String(bar);
    moments.append(option);
  }
  if (chords.length) reviewMoment("Opening " + chords[0].name, chords[0].start);
  const anticipation = chords.find(
    (c) => c.start > 11.75 && c.start < 12 && c.end >= 12,
  );
  if (anticipation)
    reviewMoment(
      anticipation.name + " before bar 13",
      (anticipation.start + 12) / 2,
    );
  if (sections.length > 1)
    reviewMoment(
      sections[0].name + " → " + sections[1].name,
      sections[0].end - 1 / sections[0].beats,
    );
  moments.addEventListener("change", () => {
    if (!moments.value) return;
    setPlaying(false);
    seek(Number(moments.value));
    setFollowing(true);
    moments.value = "";
  });
  el("title").textContent = score.title;
  el("title").title = score.title;
  el("total-bars").textContent = totalBars;
  el("tablet").onclick = () => mode(false);
  el("phone").onclick = () => mode(true);
  el("play").onclick = () => setPlaying(!playing);
  el("prev").onclick = () =>
    seek(
      clock() >= duration
        ? totalBars - 1
        : Math.floor(positionAt(clock()).bar) - 1,
    );
  el("next").onclick = () => seek(Math.floor(positionAt(clock()).bar) + 1);
  el("follow").onclick = () => setFollowing(!following);
  el("arrangement").onclick = () =>
    preview.hidden
      ? openPreview(sectionIndex, el("arrangement"))
      : closePreview(true);
  el("section-choice").onchange = (e) => setPreview(Number(e.target.value));
  el("jump").onclick = () => {
    if (phone) {
      closePreview(true);
      seek(sections[selectedSection].start);
      setFollowing(true);
    }
  };
  el("close").onclick = () => closePreview(true);
  document.addEventListener("pointerdown", (e) => {
    if (!e.target.closest(".map-wrap")) closePreview(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !preview.hidden) {
      closePreview(true);
      return;
    }
    if (
      e.code === "Space" &&
      (e.target === document.body || e.target === player)
    ) {
      e.preventDefault();
      setPlaying(!playing);
    }
  });
  const browse = () => {
    if (following) setFollowing(false);
  };
  chart.addEventListener(
    "wheel",
    (e) => {
      if (e.deltaY) browse();
    },
    { passive: true },
  );
  chart.addEventListener("touchmove", browse, { passive: true });
  chart.addEventListener("keydown", (e) => {
    const page = chart.clientHeight * 0.9;
    const distances = {
      ArrowDown: 40,
      ArrowUp: -40,
      PageDown: page,
      PageUp: -page,
      Home: -chart.scrollHeight,
      End: chart.scrollHeight,
      " ": e.shiftKey ? -page : page,
    };
    if (!Object.hasOwn(distances, e.key)) return;
    e.preventDefault();
    browse();
    // A pending native PageDown animation can continue after Resume following.
    chart.scrollBy({ top: distances[e.key], behavior: "instant" });
  });
  chart.addEventListener(
    "scroll",
    () => {
      if (Math.abs(chart.scrollTop - expectedScroll) > 1) browse();
    },
    { passive: true },
  );
  window.addEventListener("resize", viewport);
  render();
  mode(phone);
  document.fonts.ready.then(viewport);
})();
