import type { SongPosition } from "./song-types";
export type Selection = { session: string; take: string; pending?: boolean };
export type SoundcheckPassage = Selection & {
  generation: string;
  repeat?: boolean;
  section: {
    kind: "whole" | "marker" | "custom";
    index?: number;
    start: number;
    end: number;
  };
  live_inputs: number[];
};
export type RoomExport = Selection & {
  id: string;
  generation: string;
  created_at: string;
  frames: number;
  sample_rate: number;
  section: { name: string; start: number; end: number };
  peak: number;
  clipped_samples: number;
  simulated: boolean;
};
export type RoomExportStatus = {
  state: string;
  id?: string;
  session?: string;
  take?: string;
  generation?: string;
  section?: { name: string; start: number; end: number };
  frames?: number;
  total_frames?: number;
  error?: string;
  simulated?: boolean;
  export?: RoomExport;
};
export type Channel = { input: number; name: string; filename?: string };
export type Loop = { enabled: boolean; start: number; end: number };
export type Marker = { name: string; seconds: number; end_seconds?: number };
export type Revision = {
  revision: string;
  can_undo: boolean;
  can_redo: boolean;
  history: { id: string; at: string | null; label: string; current: boolean }[];
};
export type Annotations = Revision & {
  markers: Marker[];
  notes: string;
  favourite: boolean;
  tags?: string[];
};
export type Mix = {
  groups?: RoomGroup[];
  gains?: Record<string, number>;
  restore_gains?: Record<string, number>;
  icons?: Record<string, string>;
  master_db: number;
  channels: {
    input: number;
    gain_db: number;
    pan: number;
    mute: boolean;
    solo: boolean;
    off?: boolean;
  }[];
};
export type CommitCandidate = {
  role: "previous" | "new";
  generation: string;
  frames: number;
  sample_rate: number;
  channels: number;
  verified: boolean;
  error?: string;
};
export type Take = Selection & {
  transaction?: string;
  candidates?: CommitCandidate[];
  generation: string;
  status: string;
  frames: number;
  sample_rate: number;
  channels: Channel[];
  created_at?: string;
  mix: Mix;
  mix_history: Revision;
  annotations: Annotations;
  preview_ready: boolean;
  preview?: { attenuation_db: number };
  attempts?: { status?: string; generation: string; error?: string; created_at?: string }[];
};
export type Status = {
  capture_protected?: boolean;
  songs?: {
    reference?: boolean;
    run_id: string;
    song_id: string;
    title: string;
    capture: boolean;
    preview?: boolean;
    timeline_preview?: boolean;
    stop_at_end?: boolean;
    record_tail_seconds?: number;
    warnings: string[];
    click_enabled?: boolean | null;
    voice_enabled?: boolean | null;
  } | null;
  room_export?: RoomExportStatus;
  usb_check?: {
    state: "not-checked" | "running" | "passed" | "failed" | "simulated";
    message: string;
    checked_at?: string;
    recovery_required?: boolean;
  };
  stereo_return_active?: boolean;
  click_return_active?: boolean;
  click_recording_active?: boolean;
  capture_interrupted?: boolean;
  recovery_pending?: boolean;
  playback_mode?: "multitrack" | "stereo" | "audition";
  playback_generation?: string;
  room?: Record<string, { revision: string; ready: boolean; epoch: number }>;
  backups?: BackupStatus;
  state: string;
  loaded: Selection | null;
  armed:
    | (Selection & { mode: string; channels: Channel[]; song_run_id?: string })
    | null;
  active: (Selection & { channels: Channel[]; song_run_id?: string }) | null;
  error?: string;
  storage_error?: string;
  free_bytes: number;
  reserve_bytes?: number;
  health?: {
    temperature_c: number | null;
    power: string;
    usb?: string;
    load: number | null;
    uptime_seconds: number | null;
  };
  appliance?: {
    available?: boolean;
    clock?: {
      available: boolean;
      unix_ms: number;
      timezone?: string;
      ntp_enabled?: boolean;
      source?: "internet" | "device" | "unverified";
      error?: string;
    };
    current?: string;
    previous?: string;
    activation_pending?: boolean;
    releases?: { id: string; label: string }[];
    links?: { interface: string; carrier: boolean | null }[];
    network?: { interface: string; address: string }[];
    job?: { state: string; message: string };
  };
  sample_rate: number;
  engine_online: boolean;
  engine: {
    reference_frame?: number;
    song_ending?: boolean;
    song_auto_finished?: boolean;
    song_recording?: boolean;
    record_tail_remaining_seconds?: number;
    song_position?: SongPosition | null;
    song_run_id?: string;
    song_pending_delta?: number;
    song_jump_pending?: boolean;
    seconds: number;
    meters: number[];
    xruns: number;
    capture_queue_capacity_blocks?: number;
    capture_queue_high_water_blocks?: number;
    capture_sync_max_ms?: number;
    mode: string;
    mix_meters?: number[];
    gain_reduction_db?: number;
    simulated?: boolean;
    peak_hold?: number[];
    clipped_samples?: number[];
  };
  mixer: { channels: Channel[]; ip: string; error?: string };
  routing: { mode: string; error?: string; backup_available: boolean };
  console: {
    last_read_age_ms?: number | null;
    retry_seconds?: number;
    state?: string;
    status?: string;
    ip?: string;
    device?: string;
    error?: string;
  };
  soundcheck: {
    active: boolean;
    recovery_required?: boolean;
    return_available: boolean;
    error?: string;
    loop: Loop;
    live_inputs?: number[];
    transition_ms?: number;
  };
  sharing: {
    enabled: boolean;
    active?: boolean;
    read_only?: boolean | null;
    legacy_discovery?: boolean | null;
    avahi?: "active" | "inactive" | "unknown";
    network?: "ready" | "waiting" | "different-subnet" | "unknown";
    addresses?: string[];
    available?: boolean;
    path?: string;
    error?: string;
  };
  render: { state: string; error?: string; attenuation_db?: number };
  library_change?: { at: string; before: Selection; after: Selection };
};
export type RoomGroup = {
  id: string;
  name: string;
  members: number[];
  icon: string;
};
export type RoomControls = {
  bases: number[];
  groups: RoomGroup[];
  gains: Record<string, number>;
  restore_gains?: Record<string, number>;
  icons: Record<string, string>;
};
export type RoomPreset = {
  id: string;
  name: string;
  names: string[];
  controls: RoomControls;
  scenario?: string;
  created_at?: string;
  updated_at?: string;
};
export type RoomState = Revision & {
  destination: string;
  identity: string;
  epoch: number;
  ready: boolean;
  error?: string;
  value: RoomControls & {
    presets: RoomPreset[];
    scenarios?: { id: string; name: string }[];
  };
  names: string[];
  colors: number[];
  labels: Record<string, string>;
  pairs: number[][];
  master_db: number;
  actual_db: number[];
  meters: number[];
  editing: boolean;
};
export type RoomPreview = {
  token: string;
  name: string;
  names: string[];
  current: string[];
  levels: number[];
  before: number[];
};
export type Peaks = {
  generation: string;
  channels: { input: number; peaks: number[] }[];
};
export type BackupEvidence = {
  verified_at?: string;
  restored_at?: string;
  scope?: "full" | "state-only";
  coverage?: { takes: number; songs: number; profiles: number; room_documents: number };
};
export type BackupStatus = {
  revision: string;
  identity?: { fstype: string } | null;
  total_bytes?: number;
  enabled: boolean;
  path: string;
  available: boolean;
  message: string;
  checked_at: string | null;
  free_bytes?: number;
  job: {
    state: string;
    action?: string;
    message?: string;
    copied_bytes?: number;
    total_bytes?: number;
    result?: BackupEvidence & { session?: string; take?: string; snapshot?: string };
    at?: string;
  };
};
export type ShowTarget = Selection & {
  generation: string;
  start: number;
  end: number;
};
export type ShowItem = {
  id: string;
  name: string;
  notes: string;
  status: "pending" | "checked" | "issue";
  target?: ShowTarget;
};
export type Show = {
  id: string;
  name: string;
  date: string;
  notes: string;
  items: ShowItem[];
};
export type ShowDocument = Revision & { shows: Show[] };
