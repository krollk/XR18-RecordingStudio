"use strict";
(function (root) {
  const key = "xr18-studio-preferences-v1";
  function normalize(value) {
    const result = {selection:null, inputs:Array.from({length:18}, (_,i)=>i+1), names:{}, playbackMode:"multitrack"};
    if (!value || value.version !== 1) return result;
    const s = value.selection;
    if (s && typeof s.session === "string" && s.session.length <= 80 && typeof s.take === "string" && s.take.length <= 80) result.selection = {session:s.session,take:s.take,pending:s.pending === true};
    if (Array.isArray(value.inputs) && value.inputs.every(n=>Number.isInteger(n) && n>=1 && n<=18)) result.inputs = [...new Set(value.inputs)];
    for (let i=1; i<=18; i++) if (typeof value.names?.[i] === "string" && value.names[i].length <= 80) result.names[i] = value.names[i];
    if (value.playbackMode === "stereo") result.playbackMode = "stereo";
    return result;
  }
  function read(storage) { try { return normalize(JSON.parse(storage.getItem(key))); } catch (_) { return normalize(null); } }
  function write(storage, value) { try { storage.setItem(key, JSON.stringify({version:1,...value})); return true; } catch (_) { return false; } }
  const api = {read,write,normalize};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.StudioPreferences = api;
})(typeof window !== "undefined" ? window : this);
