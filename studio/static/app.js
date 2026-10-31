"use strict";
const $ = id => document.getElementById(id);
const remembered = StudioPreferences.read(localStorage);
const app = {status: null, detail: null, selection:remembered.selection || {session:"",take:"",pending:false}, takes: [], busy: false, connected: false, renderKey: "", sessionRequest: 0, mixDirty: false, detailRequest:0};
function remember() {
  const names = {}; document.querySelectorAll(".input-strip").forEach(row=>{names[row.dataset.input] = row.querySelector(".channel-name").value;});
  StudioPreferences.write(localStorage,{selection:{...app.selection},inputs:channels().map(c=>c.input),names,playbackMode:$("playback-mode").value});
}
function message(error) { $("error-text").textContent = error.message || String(error); $("error").hidden = false; if ($("library-dialog").open) { $("library-error").textContent = error.message || String(error); $("library-error").hidden = false; } if ($("delete-dialog").open) { $("delete-error").textContent = error.message || String(error); $("delete-error").hidden = false; } }
$("dismiss-error").onclick = () => { $("error").hidden = true; };
function settingsVisible(visible) { $("settings-panel").hidden = !visible; $("settings-open").setAttribute("aria-expanded", String(visible)); }
$("settings-open").onclick = () => settingsVisible($("settings-panel").hidden);
$("settings-close").onclick = () => settingsVisible(false);
$("sharing-enabled").onchange = () => action(async () => {
  try { applyStatus(await api("/api/sharing", {enabled:$("sharing-enabled").checked})); }
  finally { applyStatus(await api("/api/status")); }
});
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json", "X-Studio-Client":"1"}, body:JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
async function action(fn) {
  if (app.busy) return;
  app.busy = true; updateControls();
  try { await fn(); applyStatus(await api("/api/status")); }
  catch (error) { message(error); }
  finally { app.busy = false; updateControls(); }
}
function clock(seconds, hours = true) {
  seconds = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = seconds % 60;
  return (hours ? `${String(h).padStart(2,"0")}:` : h ? `${h}:` : "") + `${String(m).padStart(2,"0")}:${String(s).padStart(2,"0")}`;
}
function takeURL(prefix, session, take) { return `${prefix}/${encodeURIComponent(session)}/${encodeURIComponent(take)}`; }
function channels() {
  return [...document.querySelectorAll(".input-strip")].filter(row => row.querySelector(".channel-select").checked).map(row => ({input:Number(row.dataset.input), name:row.querySelector(".channel-name").value}));
}
for (let input = 1; input <= 18; input++) {
  const row = document.createElement("div"); row.className = "input-strip"; row.dataset.input = input;
  const top = document.createElement("div"); top.className = "input-top";
  const label = document.createElement("span"); label.textContent = String(input).padStart(2,"0");
  const select = document.createElement("input"); select.type = "checkbox"; select.checked = remembered.inputs.includes(input); select.className = "channel-select"; select.setAttribute("aria-label",`Record input ${input}`);
  select.onchange = () => { $("channel-count").textContent = `${channels().length} inputs selected`; remember(); };
  top.append(label,select);
  const meter = document.createElement("div"); meter.className = "meter"; meter.setAttribute("aria-label",`Input ${input} level`); meter.setAttribute("role","meter"); meter.setAttribute("aria-valuemin","-60"); meter.setAttribute("aria-valuemax","0");
  const fill = document.createElement("div"); fill.className = "meter-fill"; meter.append(fill);
  const name = document.createElement("input"); name.className = "channel-name"; name.value = remembered.names[input] || `Input ${input}`; name.maxLength = 80; name.setAttribute("aria-label",`Name for input ${input}`);
  name.oninput = () => { $("sync-names").checked = false; localStorage.setItem("xr18-manual-names", "true"); remember(); };
  row.append(top,meter,name); $("inputs").append(row);
}
$("channel-count").textContent = `${channels().length} inputs selected`;
$("playback-mode").value = remembered.playbackMode;
$("playback-mode").onchange = remember;
$("select-all").onclick = () => { document.querySelectorAll(".channel-select").forEach(box => {box.checked = true;}); $("channel-count").textContent = "18 inputs selected"; remember(); };
$("sync-names").checked = localStorage.getItem("xr18-manual-names") !== "true";
$("sync-names").onchange = () => { localStorage.setItem("xr18-manual-names", String(!$("sync-names").checked)); if (app.status) applyStatus(app.status); };
$("refresh-names").onclick = () => action(async () => { applyStatus(await api("/api/refresh-names", {})); });
for (const mode of ["recording", "playback", "restore"]) $("route-" + mode).onclick = () => action(async () => { applyStatus(await api("/api/routing", {mode})); });
$("route-refresh").onclick = () => action(async () => { applyStatus(await api("/api/refresh-routing", {})); });
async function refreshSessions() {
  const data = await api("/api/sessions");
  app.sessions = data.sessions;
  if (app.selection.session && !app.selection.pending && !data.sessions.includes(app.selection.session)) app.selection = {session:"",take:""};
  if (!app.selection.session) {
    const target = app.status?.armed || app.status?.active || app.status?.loaded;
    app.selection = {session:target?.session || "", take:target?.take || ""};
  }
  await refreshTakes();
}
async function refreshTakes() {
  const {session,take:previous} = app.selection, sequence = ++app.sessionRequest;
  app.takes = []; selectedTake();
  const data = session ? await api(`/api/sessions/${encodeURIComponent(session)}/takes`) : {takes:[]};
  if (sequence !== app.sessionRequest) return;
  app.takes = data.takes;
  app.selection.take = data.takes.some(t => t.take === previous) ? previous : "";
  if (app.sessions?.includes(session)) app.selection.pending = false;
  remember();
  selectedTake();
}
function selectedTake() {
  const selected = app.takes.find(t => t.take === app.selection.take);
  renderSelection();
  $("take-info").textContent = selected ? `${selected.channels?.length || selected.attempts?.at(-1)?.channels?.length || 0} tracks · ${selected.status}${selected.status === "complete" ? ` · ${selected.sample_rate/1000} kHz` : ""}` : "Choose a session in the browser, then Arm new to record.";
  $("attempts").textContent = selected?.attempts?.length ? `${selected.attempts.length} incomplete recording attempt(s) retained on disk.` : "";
  updateControls();
}
function renderSelection() {
  const selected = app.takes.find(t => t.take === app.selection.take);
  const target = app.status?.armed || app.status?.active;
  $("session").textContent = target?.session || app.selection.session || "No session selected";
  $("take").textContent = target?.take || (selected ? `${selected.take} · ${selected.status === "complete" ? clock(selected.frames/selected.sample_rate,false) : "incomplete"}` : "No take selected");
}
for (const [id,mode] of [["arm-new","new"],["arm-overwrite","overwrite"]]) $(id).onclick = () => action(async () => {
  applyStatus(await api("/api/arm",{mode,...app.selection,channels:channels(),sync_names:$("sync-names").checked}));
});
for (const id of ["start","stop","disarm","pause"]) $(id).onclick = () => action(async () => { applyStatus(await api(`/api/${id}`,{})); });
$("play").onclick = () => action(async () => {
  $("preview").pause(); $("playback-status").textContent = "Connecting to XR18 and verifying playback routing…";
  try {
    const selected = app.takes.find(t=>t.take === app.selection.take && t.status === "complete");
    if (app.selection.take && !selected && app.status.state !== "paused") throw new Error("The selected take has no saved audio. Choose a complete take in the recording browser.");
    const target = selected && app.status.state !== "paused" ? {session:app.selection.session,take:selected.take} : null;
    applyStatus(await api("/api/play",{mode:$("playback-mode").value,...target}));
    $("playback-status").textContent = "Playback started through XR18 USB.";
  } catch (error) { $("playback-status").textContent = `Playback did not start: ${error.message}`; throw error; }
});
$("seek").onchange = () => action(() => api("/api/seek",{seconds:Number($("seek").value)}));
function updateControls() {
  const status = app.status || {}, state = status.state, idle = state === "idle";
  const ready = app.connected && !app.busy;
  $("sharing-enabled").disabled = !ready || !status.sharing?.available;
  $("library-open").disabled = !ready;
  const rendering = status.render?.state === "rendering";
  const selected = app.takes.find(t => t.take === app.selection.take);
  $("arm-new").disabled = !ready || !idle || rendering || !app.selection.session;
  $("arm-overwrite").disabled = !ready || !idle || rendering || selected?.status !== "complete";
  $("start").disabled = !ready || state !== "armed";
  $("start").textContent = status.armed?.mode === "overwrite" ? "● Start overwrite" : "● Start";
  $("disarm").disabled = !ready || state !== "armed";
  $("stop").disabled = !ready || !["recording","playing","paused"].includes(state);
  $("select-all").disabled = !ready || !idle || rendering;
  for (const id of ["console-discover","console-connect","console-ip"]) $(id).disabled = !ready || !idle || rendering;
  document.querySelectorAll(".channel-name,.channel-select").forEach(input => {input.disabled = !ready || !idle || rendering;});
  $("sync-names").disabled = !ready || !idle || rendering;
  $("refresh-names").disabled = !ready || !idle || rendering || !status.mixer?.enabled;
  for (const mode of ["recording", "playback", "restore", "refresh"]) $("route-" + mode).disabled = !ready || !idle || rendering || !status.mixer?.enabled || (mode === "restore" && !status.routing?.backup_available);
  $("play").disabled = !ready || (!idle && state !== "paused") || !(state === "paused" || (app.selection.take ? selected?.status === "complete" : app.detail)) || rendering;
  $("play").textContent = state === "paused" ? "▶ Resume" : "▶ Play";
  $("pause").disabled = !ready || state !== "playing";
  $("seek").disabled = !ready || !["playing","paused"].includes(state);
  $("playback-mode").disabled = !idle;
  $("generate").disabled = !ready || !idle || rendering || !app.detail;
  document.querySelectorAll("#mix-tracks input,#master").forEach(input => {input.disabled = !ready || !idle || rendering;});
  updateExplorerControls();
}
function applyStatus(status) {
  const previous = app.status;
  app.status = status; document.body.className = status.state;
  if (status.library_change && status.library_change.at !== previous?.library_change?.at) {
    const {before,after,kind} = status.library_change;
    if (app.selection.session === before.session) {
      app.selection.session = after.session;
      if (!after.session || (before.take && app.selection.take === before.take)) app.selection.take = after.take || "";
    }
    if (explorer.session === before.session) {
      explorer.session = after.session;
      if (!after.session || (before.take && explorer.take === before.take)) explorer.take = after.take || "";
    }
    if (kind === "delete" && app.detail?.session === before.session && (!before.take || app.detail.take === before.take)) clearTake();
    remember();
    refreshSessions().catch(message);
    if ($("library-dialog").open) refreshExplorer().catch(message);
  }
  $("transport-state").textContent = ({idle:"UNARMED",armed:"ARMED",recording:"RECORDING",playing:"PLAYING",paused:"PAUSED",finalising:"SAVING TAKE",routing:"SWITCHING ROUTING"})[status.state] || status.state.toUpperCase();
  const target = status.armed || status.active;
  const mixer = status.mixer || {};
  const routing = status.routing || {};
  const sharing = status.sharing || {};
  const consoleStatus = status.console || {};
  $("console-status").textContent = `${({online:"XR18 connected",offline:"XR18 offline",searching:"Searching for XR18",checking:"Checking XR18",disabled:"XR18 not configured"})[consoleStatus.state] || "Checking XR18"}${consoleStatus.ip ? ` · ${consoleStatus.ip}` : ""}${consoleStatus.error ? ` · ${consoleStatus.error}` : ""}`;
  if (document.activeElement !== $("console-ip")) $("console-ip").value = consoleStatus.ip || mixer.ip || "";
  $("sharing-enabled").checked = !!sharing.enabled;
  $("sharing-path").textContent = sharing.path || "\\\\xr18-soundengineer.local\\XR18-Drive";
  $("sharing-status").textContent = sharing.error || !sharing.available ? (sharing.error || "Sharing control is not installed on this Pi.") : sharing.active ? "On · Guest read/write access is running." : sharing.enabled ? "Enabled for startup, but not running. Check the recording drive." : "Off · Windows access is disabled.";
  $("routing-mode").textContent = status.state === "routing" ? "SWITCHING…" : ({recording:"RECORDING INPUTS", playback:"USB PLAYBACK", custom:"CUSTOM ROUTING", unknown:"NOT VERIFIED"})[routing.mode] || "CHECKING";
  $("routing-status").textContent = status.state === "routing" ? "Applying and verifying XR18 routing…" : routing.error || !mixer.enabled ? (routing.error || "Set mixer_ip in the studio configuration to control routing.") : routing.updated_at ? `Checked ${new Date(routing.updated_at).toLocaleTimeString()}${routing.backup_available ? " · Original routing saved; restore is available." : " · Arm and Play switch routing automatically."}` : "Reading XR18 routing…";
  for (const mode of ["recording", "playback"]) $("route-" + mode).setAttribute("aria-pressed", String(routing.mode === mode && !routing.error));
  $("names-status").textContent = target ? "Names frozen for this take." : !$("sync-names").checked ? "Manual names enabled. Check Use XR18 names to restore automatic labels." : !mixer.enabled ? "Automatic names need mixer_ip in the studio configuration." : mixer.error ? `${mixer.error}${mixer.updated_at ? " (Last synced names retained.)" : " (Using manual/default names.)"}` : mixer.updated_at ? `Names synced from XR18 · ${mixer.ip} · ${new Date(mixer.updated_at).toLocaleTimeString()}` : "Reading XR18 names…";
  const inputNames = target?.channels || (status.state === "idle" && $("sync-names").checked ? mixer.channels : null);
  if (inputNames?.length) {
    const byInput = new Map(inputNames.map(c => [c.input, c.name]));
    document.querySelectorAll(".input-strip").forEach(row => {
      const number = Number(row.dataset.input);
      if (byInput.has(number)) row.querySelector(".channel-name").value = byInput.get(number);
      if (target) row.querySelector(".channel-select").checked = byInput.has(number);
    });
    $("channel-count").textContent = `${channels().length} inputs selected`;
    if (target) remember();
  }
  $("mode-label").textContent = target ? (target.mode === "overwrite" ? "OVERWRITE · Previous audio protected until saved" : "NEW TAKE · Separate folder") : status.state === "idle" ? "Choose a session, then arm a take" : status.state === "routing" ? "Changing and verifying mixer inputs" : "XR18 USB playback";
  $("destination").textContent = target ? `${target.session} / ${target.take} · ${target.channels.length} inputs` : status.loaded ? `Loaded: ${status.loaded.session} / ${status.loaded.take}` : "No recording armed";
  const seconds = ["recording","playing","paused","finalising"].includes(status.state) ? status.engine?.seconds || 0 : 0;
  $("clock").textContent = clock(seconds);
  $("drive-space").textContent = status.storage_error || `${(status.free_bytes/1e9).toFixed(1)} GB available`;
  $("drive-dot").style.background = status.storage_error ? "#f18c7f" : "#c6dda8";
  $("rate-label").textContent = `${status.sample_rate/1000} kHz · 24-BIT${status.engine?.simulated ? " · SIMULATED AUDIO" : " · XR18 USB"}`;
  if (status.error && status.error !== previous?.error) message(status.error);
  if (status.engine?.meters) document.querySelectorAll(".input-strip").forEach((row,index) => {
    const active = ["armed","recording","playing"].includes(status.state);
    const db = active ? Math.max(-60,20*Math.log10(Math.max(0.000001,status.engine.meters[index] || 0))) : -60;
    row.querySelector(".meter-fill").style.height = `${Math.min(100,(db+60)/60*100)}%`;
    row.querySelector(".meter").setAttribute("aria-valuenow",String(Math.round(db)));
  });
  if (app.detail) {
    $("seek").max = String(app.detail.frames/app.detail.sample_rate);
    if (!$("seek").matches(":active")) $("seek").value = String(["playing","paused"].includes(status.state) ? seconds : 0);
    $("position-label").textContent = `${clock(["playing","paused"].includes(status.state)?seconds:0,false)} / ${clock(app.detail.frames/app.detail.sample_rate,false)}`;
  }
  const render = status.render || {};
  $("render-state").textContent = render.state === "rendering" ? "GENERATING…" : render.state === "queued" ? "QUEUED" : app.mixDirty ? "UNSAVED MIX" : app.detail?.preview_ready ? "PREVIEW READY" : "NO PREVIEW";
  const key = JSON.stringify(render);
  if (key !== app.renderKey) {
    app.renderKey = key;
    if (render.state === "error") message(render.error);
    if (render.state === "complete" && app.detail?.session === render.session && app.detail?.take === render.take) reloadDetail().catch(message);
  }
  if (previous && ["recording","finalising"].includes(previous.state) && status.state === "idle") {
    if (status.loaded) app.selection = {...status.loaded};
    refreshSessions().catch(message);
    if (status.loaded) reloadDetail(status.loaded).catch(message);
  } else if (status.loaded && (!app.detail || app.detail.session !== status.loaded.session || app.detail.take !== status.loaded.take)) reloadDetail(status.loaded).catch(message);
  if (!status.loaded && app.detail) clearTake();
  renderSelection();
  updateControls();
}
function slider(min,max,step,value,format,label) {
  const wrapper = document.createElement("div"); wrapper.className = "mix-slider";
  const input = document.createElement("input"); input.type = "range"; Object.assign(input,{min,max,step,value}); input.setAttribute("aria-label",label);
  const output = document.createElement("output"); output.textContent = format(Number(value));
  input.oninput = () => {output.textContent = format(Number(input.value)); markMixDirty();}; wrapper.append(input,output); return wrapper;
}
function showTake(detail) {
  app.detail = detail; app.mixDirty = false;
  $("loaded-name").textContent = detail.take; $("loaded-session").textContent = `${detail.session} · ${detail.channels.length} tracks`;
  $("mix-empty").hidden = true; $("mix-controls").hidden = false;
  $("mix-tracks").replaceChildren();
  for (const channel of detail.mix.channels) {
    const row = document.createElement("div"); row.className = "mix-row"; row.dataset.input = channel.input;
    const name = document.createElement("span"); name.className = "mix-name"; name.textContent = detail.channels.find(c => c.input === channel.input).name;
    const gain = slider(-60,12,0.5,channel.gain_db,v=>`${v} dB`,`${name.textContent} volume`); gain.querySelector("input").className = "gain";
    const pan = slider(-1,1,0.05,channel.pan,v=>v===0?"C":`${Math.round(Math.abs(v)*100)}${v<0?"L":"R"}`,`${name.textContent} pan`); pan.querySelector("input").className = "pan";
    const switches = document.createElement("div"); switches.className = "mix-switches";
    for (const [key,text] of [["mute","M"],["solo","S"]]) { const label = document.createElement("label"), box = document.createElement("input"); box.type = "checkbox"; box.className = key; box.checked = channel[key]; box.setAttribute("aria-label",`${key} ${name.textContent}`); box.onchange = markMixDirty; label.append(box,document.createTextNode(text)); switches.append(label); }
    row.append(name,gain,pan,switches); $("mix-tracks").append(row);
  }
  $("master").value = detail.mix.master_db; $("master-value").textContent = `${detail.mix.master_db} dB`;
  const base = takeURL("/api/files",detail.session,detail.take);
  $("archive").href = takeURL("/api/archive",detail.session,detail.take); $("archive").hidden = false;
  $("track-downloads").replaceChildren();
  for (const c of detail.channels) { const a = document.createElement("a"); a.className = "track-download"; const filename = c.filename || `ch-${String(c.input).padStart(2,"0")}.wav`; a.href = `${base}/${encodeURIComponent(filename)}?download=1`; a.textContent = `↓ ${c.name}`; a.title = filename; $("track-downloads").append(a); }
  $("preview").pause(); $("preview").removeAttribute("src"); $("preview").hidden = !detail.preview_ready; $("mix-download").hidden = !detail.preview_ready;
  if (detail.preview_ready) { $("preview").src = `${base}/preview.mp3?v=${encodeURIComponent(detail.preview.created_at)}`; $("mix-download").href = `${base}/mix.wav?download=1`; }
  $("attenuation").textContent = detail.preview_ready ? `Peak protection: ${detail.preview.attenuation_db.toFixed(1)} dB` : "";
  updateControls();
}
async function reloadDetail(target = app.detail) {
  if (!target) return;
  const sequence = ++app.detailRequest;
  const detail = await api(takeURL("/api/takes",target.session,target.take));
  if (sequence === app.detailRequest && app.status?.loaded?.session === target.session && app.status.loaded.take === target.take) showTake(detail);
}
function clearTake() {
  ++app.detailRequest;
  app.detail = null; app.mixDirty = false;
  $("loaded-name").textContent = "No take loaded"; $("loaded-session").textContent = "Choose a saved take in the recording browser.";
  $("preview").pause(); $("preview").removeAttribute("src"); $("preview").hidden = true;
  $("archive").hidden = true; $("mix-download").hidden = true; $("track-downloads").replaceChildren();
  $("mix-controls").hidden = true; $("mix-empty").hidden = false; $("mix-tracks").replaceChildren();
  $("seek").value = "0"; $("position-label").textContent = "00:00 / 00:00"; $("attenuation").textContent = "";
}
function markMixDirty() { app.mixDirty = true; if (app.detail) app.detail.preview_ready = false; $("preview").pause(); $("preview").hidden = true; $("mix-download").hidden = true; $("render-state").textContent = "UNSAVED MIX"; }
$("master").oninput = () => {$("master-value").textContent = `${$("master").value} dB`; markMixDirty();};
$("generate").onclick = () => action(async () => {
  const detail = app.detail;
  const mix = {master_db:Number($("master").value),channels:[...document.querySelectorAll(".mix-row")].map(row=>({input:Number(row.dataset.input),gain_db:Number(row.querySelector(".gain").value),pan:Number(row.querySelector(".pan").value),mute:row.querySelector(".mute").checked,solo:row.querySelector(".solo").checked}))};
  await api("/api/mix",{session:detail.session,take:detail.take,mix});
  app.mixDirty = false;
  await api("/api/render",{session:detail.session,take:detail.take});
});
const explorer = {session:"", take:"", takes:[], request:0, loading:false, naming:null, deletion:null};
function explorerTake() { return explorer.takes.find(t => t.take === explorer.take); }
function updateExplorerControls() {
  const idle = app.connected && !app.busy && app.status?.state === "idle" && app.status?.render?.state !== "rendering";
  const session = !!explorer.session && app.sessions?.includes(explorer.session), selected = explorerTake();
  $("library-new").disabled = !idle;
  $("library-rename-session").disabled = !idle || !session || explorer.loading;
  $("library-rename-take").disabled = !idle || !selected || explorer.loading;
  $("library-delete-session").disabled = !idle || !session || explorer.loading;
  $("library-delete-take").disabled = !idle || !selected || explorer.loading;
  $("library-use-session").disabled = !idle || !session || explorer.loading;
  $("library-load").disabled = !idle || selected?.status !== "complete" || explorer.loading;
  $("library-save-name").disabled = !idle || explorer.loading;
  $("delete-confirm").disabled = !idle || !explorer.deletion;
  $("delete-cancel").disabled = app.busy;
  $("library-help").textContent = app.status?.state !== "idle" ? "Browsing is available. Stop and disarm before loading or changing folders." : "Folder changes also appear on the Windows share. Deleting requires confirmation.";
}
function renderExplorer() {
  $("library-sessions").replaceChildren();
  for (const session of app.sessions || []) {
    const button = document.createElement("button"); button.className = "session-folder"; button.textContent = `▰ ${session}`;
    button.setAttribute("aria-pressed", String(session === explorer.session));
    button.onclick = () => { explorer.session = session; explorer.take = ""; cancelExplorerName(); readExplorerTakes().catch(message); };
    $("library-sessions").append(button);
  }
  $("library-path").textContent = `recordings / ${explorer.session || ""}`;
  $("library-takes").replaceChildren();
  const filter = $("library-search").value.toLocaleLowerCase();
  const visible = explorer.takes.filter(t => t.take.toLocaleLowerCase().includes(filter));
  for (const take of visible) {
    const row = document.createElement("tr"); row.dataset.take = take.take; row.classList.toggle("selected", take.take === explorer.take);
    const cell = document.createElement("td"), button = document.createElement("button");
    button.className = "take-file"; button.textContent = `▤ ${take.take}`; button.setAttribute("aria-pressed", String(take.take === explorer.take));
    const select = () => {
      explorer.take = take.take; cancelExplorerName();
      for (const item of $("library-takes").children) { const selected = item.dataset.take === explorer.take; item.classList.toggle("selected", selected); item.querySelector("button").setAttribute("aria-pressed", String(selected)); }
      showExplorerSelection(); updateExplorerControls();
    };
    button.onclick = select; row.onclick = event => { if (event.target !== button) select(); };
    button.ondblclick = () => { if (!$("library-load").disabled) loadExplorerTake(); };
    cell.append(button); row.append(cell);
    const values = [take.created_at ? new Date(take.created_at).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"}) : "—", take.status === "complete" ? clock(take.frames/take.sample_rate,false) : "—", String(take.channels?.length || take.attempts?.at(-1)?.channels?.length || 0), take.status === "complete" ? "Saved" : "Incomplete"];
    for (const value of values) { const td = document.createElement("td"); td.textContent = value; row.append(td); }
    $("library-takes").append(row);
  }
  $("library-empty").hidden = visible.length > 0;
  $("library-empty").textContent = explorer.loading ? "Reading recordings…" : !explorer.session ? "Choose a session folder, or choose New session." : filter ? "No takes match your filter." : "No takes yet. Arm new, then Start to record here.";
  showExplorerSelection();
  updateExplorerControls();
}
function showExplorerSelection() {
  const selected = explorerTake();
  $("library-selection").textContent = selected ? `${selected.take} · ${(selected.channels || selected.attempts?.at(-1)?.channels || []).map(c => `${c.input}: ${c.name}`).join(" · ")}${selected.attempts?.length ? ` · ${selected.attempts.length} incomplete attempt(s) retained` : ""}` : `${explorer.takes.length} take(s) · Select a take to see its inputs.`;
}
async function readExplorerTakes() {
  const session = explorer.session, sequence = ++explorer.request;
  explorer.loading = true; explorer.takes = []; renderExplorer();
  try {
    const data = session ? await api(`/api/sessions/${encodeURIComponent(session)}/takes`) : {takes:[]};
    if (sequence !== explorer.request) return;
    explorer.takes = data.takes;
    if (!explorer.takes.some(t => t.take === explorer.take)) explorer.take = "";
  } finally { if (sequence === explorer.request) { explorer.loading = false; renderExplorer(); } }
}
async function refreshExplorer() {
  app.sessions = (await api("/api/sessions")).sessions;
  if (!app.sessions.includes(explorer.session)) explorer.session = app.sessions[0] || "";
  await readExplorerTakes();
}
$("library-open").onclick = () => {
  explorer.session = app.selection.session; explorer.take = app.selection.take;
  $("library-search").value = ""; $("library-error").hidden = true; cancelExplorerName();
  $("library-dialog").showModal(); refreshExplorer().catch(message);
};
$("library-close").onclick = () => $("library-dialog").close();
$("library-refresh").onclick = () => refreshExplorer().catch(message);
$("library-search").oninput = () => { if (!explorer.takes.filter(t => t.take.toLocaleLowerCase().includes($("library-search").value.toLocaleLowerCase())).some(t => t.take === explorer.take)) explorer.take = ""; renderExplorer(); };
function cancelExplorerName() { explorer.naming = null; $("library-name-form").hidden = true; }
$("library-cancel-name").onclick = cancelExplorerName;
function nameExplorer(kind) {
  explorer.naming = {kind, session:explorer.session, take:explorer.take};
  $("library-name-label").textContent = kind === "new" ? "New session name" : `Rename ${kind}`;
  $("library-name").value = kind === "new" ? "" : kind === "session" ? explorer.session : explorer.take;
  $("library-name-hint").textContent = kind === "new" ? "Chooses your recording destination. Folders are created only when you press Start." : "Audio, mixes and incomplete attempts stay together. Existing folders cannot be replaced.";
  $("library-save-name").textContent = kind === "new" ? "Use new session" : "Save name";
  $("library-name-form").hidden = false; $("library-name").focus(); $("library-name").select();
}
$("library-new").onclick = () => nameExplorer("new");
$("library-rename-session").onclick = () => nameExplorer("session");
$("library-rename-take").onclick = () => nameExplorer("take");
$("library-name-form").onsubmit = event => {
  event.preventDefault();
  const naming = explorer.naming, name = $("library-name").value.trim();
  if (!naming || !name) return;
  action(async () => {
    if (naming.kind === "new") {
      // The server validates a session at Arm. No drive writes here.
      app.selection = {session:name,take:"",pending:true}; remember(); await refreshTakes();
      cancelExplorerName(); $("library-dialog").close(); return;
    }
    const result = await api("/api/rename", {session:naming.session, ...(naming.kind === "take" ? {take:naming.take} : {}), name});
    explorer.session = result.session; if (result.take) explorer.take = result.take;
    cancelExplorerName(); applyStatus(await api("/api/status")); await refreshExplorer();
  });
};
async function useExplorerSession() {
  app.selection = {session:explorer.session,take:explorer.take,pending:false}; remember(); await refreshTakes();
}
$("library-use-session").onclick = () => action(async () => { await useExplorerSession(); $("library-dialog").close(); });
function loadExplorerTake() { return action(async () => { const target = {session:explorer.session,take:explorer.take}; showTake(await api("/api/load",target)); await useExplorerSession(); $("library-dialog").close(); }); }
$("library-load").onclick = loadExplorerTake;
for (const kind of ["session","take"]) $("library-delete-" + kind).onclick = async () => {
  await action(async () => {
  const target = {session:explorer.session, ...(kind === "take" ? {take:explorer.take} : {})};
  const summary = await api("/api/prepare-delete", target);
  explorer.deletion = {...summary};
  $("delete-title").textContent = kind === "take" ? "Delete this take?" : "Delete this session?";
  $("delete-target").textContent = summary.take ? `${summary.session} / ${summary.take}` : summary.session;
  $("delete-summary").textContent = `${summary.takes} take(s) · ${summary.files} file(s) · approximately ${(summary.bytes/1e6).toFixed(1)} MB. ${kind === "session" ? "Every take in this session will be removed." : "Other takes in this session will be kept."}`;
    $("delete-error").hidden = true; $("delete-dialog").showModal();
  });
  if ($("delete-dialog").open) $("delete-cancel").focus();
};
$("delete-cancel").onclick = () => $("delete-dialog").close();
$("delete-dialog").onclose = () => { explorer.deletion = null; updateExplorerControls(); };
$("delete-dialog").oncancel = event => { if (app.busy) event.preventDefault(); };
$("delete-confirm").onclick = () => action(async () => {
  const target = explorer.deletion;
  if (!target) return;
  const result = await api("/api/delete", {session:target.session,take:target.take,token:target.token,confirmed:true});
  $("delete-dialog").close(); cancelExplorerName();
  applyStatus(await api("/api/status")); await refreshSessions(); await refreshExplorer();
  if (result.cleanup_error) message(result.cleanup_error);
});
let reconnect;
for (const [id,manual] of [["console-discover",false],["console-connect",true]]) $(id).onclick = () => action(async()=>{ applyStatus(await api("/api/console", manual ? {ip:$("console-ip").value.trim()} : {})); });
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws`);
  ws.onopen = () => { app.connected = true; $("connection").textContent = "● App connected"; api("/api/status").then(status=>{applyStatus(status);return refreshSessions();}).catch(message); };
  ws.onmessage = event => {try {applyStatus(JSON.parse(event.data));} catch(error) {message(error);}};
  ws.onclose = () => {app.connected = false; $("connection").textContent = "Reconnecting…"; updateControls(); clearTimeout(reconnect); reconnect = setTimeout(connect,1500);};
  ws.onerror = () => ws.close();
}
connect();
