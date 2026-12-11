import type { Song } from "./song-types";
import type { Anchor, ReferenceInfo } from "./useReferencePlayback";
import { decodePracticeOpus, practiceOpus, supportsPracticeOpus } from "./practice-opus";

export type Binding = { token: string; studio_id: string };
export type Cursor = NonNullable<ReferenceInfo["position"]>;
export type ShowtimeMode = "band" | "reference";
export type ReadySong = { id: string; song_id: string; mode: ShowtimeMode; chart_revision: string;
  map_revision?: string | null; count_in_bars?: number };
export type LiveState = {
  stem_mix?: import("./stem-mix").StemMix;
  stems_available?: boolean;
  instance: string;
  revision: number;
  controller: boolean;
  available: boolean;
  run_id: string | null;
  song_id?: string;
  count_in_bars?: number;
  ready?: ReadySong | null;
  mode?: ShowtimeMode;
  chart_revision?: string;
  map_revision?: string | null;
  bypass_section_bpm?: boolean;
  clock?: unknown;
  cursor?: Cursor | null;
  sampled_ms?: number;
  jump_pending?: boolean;
  controllable?: boolean;
  warnings?: string[];
  gains?: Record<string, number>;
};
export type LiveChart = { revision: string; song: Song; map_revision?: string | null; reference?: ReferenceInfo };
export type AudioAvailability = "none" | "reference" | "reference_and_stems";
export type SongListing = Pick<Song, "id" | "title" | "artist" | "bpm" | "meter"> & {
  audio_availability?: AudioAvailability;
};
export type PCMReference = { generation: string; sample_rate: number; frames: number; channels: number; gain: number;
  encoding?: "opus-v1";
  chunks: { asset: string; start_frame: number; frames: number; trim_start?: number; encoded_frames?: number }[] };
export type Manifest = {
  version: 1 | 2 | 3;
  revision: string;
  song: Song;
  assets: Record<string, { sha256: string; bytes: number; type: string }>;
  voice: Record<string, string>;
  reference: { asset: string; anchors: Anchor[]; review: ReferenceInfo["review"]; pcm?: PCMReference } | null;
  warnings: string[];
};
export type Pack = { key: string; manifest: Manifest; files: Record<string, Blob>; synced: number };

export class ShowtimeHttpError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function studioRequest(path: string, binding?: Binding, options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  if (binding) headers.set("Authorization", "Bearer " + binding.token);
  if (options.body) {
    headers.set("Content-Type", "application/json");
    headers.set("X-Studio-Client", "1");
  }
  const response = await fetch(path, { ...options, headers, redirect: "error", cache: "no-store" });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new ShowtimeHttpError(response.status, detail?.error || "Studio request failed (" + response.status + ")");
  }
  return response;
}

export async function request<T>(path: string, binding: Binding, options?: RequestInit): Promise<T> {
  return (await studioRequest("/api/showtime/v1/" + path, binding, options)).json();
}

export async function watch(binding: Binding, signal: AbortSignal, receive: (state: LiveState) => void) {
  const response = await studioRequest("/api/showtime/v1/events", binding, { signal });
  if (!response.body) throw new Error("Live updates are unavailable");
  const reader = response.body.getReader(), decoder = new TextDecoder();
  let buffered = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw new Error("Studio disconnected");
      buffered += decoder.decode(value, { stream: true });
      let end = buffered.indexOf("\n\n");
      while (end >= 0) {
        const line = buffered.slice(0, end);
        buffered = buffered.slice(end + 2);
        if (line.startsWith("data: ")) receive(JSON.parse(line.slice(6)));
        end = buffered.indexOf("\n\n");
      }
      if (buffered.length > 65536) throw new Error("Unexpected Showtime event");
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export async function database() {
  return new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open("xr-showtime", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("packs", { keyPath: "key" });
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}

async function local<T>(mode: IDBTransactionMode, operation: (table: IDBObjectStore) => IDBRequest<T>) {
  const db = await database();
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction("packs", mode);
      const result = operation(transaction.objectStore("packs"));
      transaction.oncomplete = () => resolve(result.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally { db.close(); }
}

export function packKey(binding: Binding, id: string) { return binding.studio_id + "/" + id; }

export async function downloadPack(binding: Binding, id: string, previous: Pack | undefined, signal: AbortSignal) {
  const audio = supportsPracticeOpus() ? "?practice_audio=" + practiceOpus : "";
  const songId = encodeURIComponent(id);
  const manifest = await request<Manifest>("pack/" + songId + audio, binding, { signal });
  if (previous?.manifest.revision === manifest.revision) return previous;
  const files: Record<string, Blob> = {};
  for (const asset of Object.values(manifest.assets)) {
    if (previous?.files[asset.sha256]) {
      files[asset.sha256] = previous.files[asset.sha256];
      continue;
    }
    const response = await studioRequest("/api/showtime/v1/asset/" + songId + "/" + asset.sha256 + audio,
      binding, { signal });
    const bytes = await response.arrayBuffer();
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
      byte => byte.toString(16).padStart(2, "0")).join("");
    if (bytes.byteLength !== asset.bytes || hash !== asset.sha256) throw new Error("Practice audio did not pass verification");
    files[asset.sha256] = new Blob([bytes], { type: asset.type });
  }
  if (manifest.version === 3) {
    const pcm = manifest.reference?.pcm;
    const first = pcm?.chunks[0];
    if (!pcm || pcm.encoding !== practiceOpus || !first || !files[first.asset]) {
      throw new Error("Compressed practice audio is incomplete");
    }
    await decodePracticeOpus(new OfflineAudioContext(2, 1, pcm.sample_rate), await files[first.asset].arrayBuffer(), first);
  }
  signal.throwIfAborted();
  const pack = { key: packKey(binding, id), manifest, files, synced: Date.now() };
  await local("readwrite", table => {
    const compactKey = practiceOpus + "/" + pack.key;
    if (manifest.version === 3 && manifest.reference) {
      // A rolled-back frontend can still open the downloaded master while offline.
      const { asset, anchors, review } = manifest.reference;
      const keys = [asset, ...Object.values(manifest.voice)];
      table.put({ ...pack, manifest: { ...manifest, version: 1, revision: "master/" + manifest.revision,
        reference: { asset, anchors, review }, assets: Object.fromEntries(keys.map(key => [key, manifest.assets[key]])) },
        files: Object.fromEntries(keys.map(key => [key, files[key]])) });
      return table.put({ ...pack, key: compactKey });
    }
    table.delete(compactKey);
    return table.put(pack);
  });
  return pack;
}

export async function localPacks(binding: Binding) {
  const packs = await local<Pack[]>("readonly", table => table.getAll());
  const prefix = binding.studio_id + "/", compact = practiceOpus + "/";
  const selected = new Map(packs.filter(pack => pack.key.startsWith(prefix)).map(pack => [pack.key, pack]));
  if (supportsPracticeOpus()) {
    for (const pack of packs) {
      if (pack.key.startsWith(compact + prefix)) {
        const key = pack.key.slice(compact.length);
        selected.set(key, { ...pack, key });
      }
    }
  }
  return [...selected.values()];
}
export function removePack(key: string) {
  return local("readwrite", table => { table.delete(practiceOpus + "/" + key); return table.delete(key); });
}

export function anchorAt(anchors: Anchor[], seconds: number) {
  let start = 0, end = anchors.length;
  while (start < end) {
    const middle = (start + end) >>> 1;
    if (anchors[middle].seconds <= seconds) start = middle + 1;
    else end = middle;
  }
  return start > 0 && start < anchors.length ? anchors[start - 1] : null;
}
