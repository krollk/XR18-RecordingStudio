import { useToast } from "./Feedback";
import { useEffect, useRef, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import {
  ArrowLeft,
  AudioLines,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Smartphone,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { api } from "./api";
import type { RoomState } from "./types";
import { Modal } from "./Modal";
import { dbText } from "./DeskControls";
import { balanceText, type OutputEq, type SavedPersonalMix } from "./personal-mix";
import { SavedPersonalMixDetails } from "./SavedPersonalMix";
import { ShowtimePresets } from "./ShowtimePresets";

type Profile = {
  id: string;
  name: string;
  revision: string;
  mixes: SavedPersonalMix[];
};
type Pairing = { id: string; profile: string; device: string; at: string; showtime_control?: boolean };
type Listing = { profiles: Profile[]; pairings: Pairing[]; unavailable?: string[] };
type PairCode = { code: string; expires_in: number; studio_id?: string; origins?: string[] };
const phoneCount = (count: number) =>
  `${count} ${count === 1 ? "phone" : "phones"}`;
type Target = { profile: string; revision: string };
type Edit = Target & {
  action: "create" | "rename-profile" | "rename";
  id?: string;
  name: string;
};
type Removal = Target & {
  action: "delete-profile" | "delete" | "revoke";
  id?: string;
  name: string;
};
type Preview = {
  token: string;
  id: string;
  name: string;
  destination: string;
  label: string;
  revision: string;
  identity: string;
  before: number[];
  levels: number[];
  names: string[];
  current: string[];
  output_eq?: Pick<OutputEq, "sourceBus" | "enabled" | "mode"> & { available: boolean };
};

export function MemberProfiles() {
  const [destinations, setDestinations] = useState<Record<string, string>>({});
  useEffect(() => {
    let current = true;
    api<RoomState>("room", { destination: "main" })
      .then((room) => {
        if (current) setDestinations(room.labels);
      })
      .catch(() => {
        // Keep numbered Aux choices available when console labels cannot be read.
      });
    return () => {
      current = false;
    };
  }, []);
  const [step, setStep] = useState<"sessions" | "takes" | "detail">("sessions");
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [unavailable, setUnavailable] = useState<string[]>([]);
  const [pairings, setPairings] = useState<Pairing[]>([]);
  const [selected, setSelected] = useState("");
  const [selectedMix, setSelectedMix] = useState("");
  const [memberSearch, setMemberSearch] = useState("");
  const [mixSearch, setMixSearch] = useState("");
  const [sort, setSort] = useState("name");
  const [view, setView] = useState<"mixes" | "phones">("mixes");
  const [dest, setDest] = useState("1");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const { show } = useToast();
  const setError = (message: string) => show(message, "error");
  const [code, setCode] = useState<{
    code: string;
    expires: number;
    name: string;
    origins: string[];
    qr: string;
  } | null>(null);
  const [addressIndex, setAddressIndex] = useState(0);
  const [preview, setPreview] = useState<
    (Preview & { profile: string; applyEq: boolean }) | null
  >(null);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [remove, setRemove] = useState<Removal | null>(null);
  const owner = useRef(
    `member-${Date.now()}-${Math.random().toString(36).slice(2)}`,
  );
  const working = useRef(false);
  const profile = profiles.find((p) => p.id === selected);
  const target = { profile: selected, revision: profile?.revision ?? "" };
  const phones = pairings.filter((p) => p.profile === selected);
  const members = profiles
    .filter((p) => p.name.toLowerCase().includes(memberSearch.toLowerCase()))
    .sort((a, b) => a.name.localeCompare(b.name));
  const mixes = (profile?.mixes ?? [])
    .filter((m) => m.name.toLowerCase().includes(mixSearch.toLowerCase()))
    .slice()
    .sort((a, b) =>
      sort === "groups"
        ? b.mix.groups.length - a.mix.groups.length ||
          a.name.localeCompare(b.name)
        : a.name.localeCompare(b.name),
    );
  const mix = mixes.find((m) => m.id === selectedMix) ?? mixes[0];
  async function reload() {
    const result = await api<Listing>("personal-mix/v1/manage", {
      action: "list",
    });
    setProfiles(result.profiles);
    setPairings(result.pairings);
    setUnavailable(result.unavailable ?? []);
    setSelected((previous) =>
      result.profiles.some((p) => p.id === previous)
        ? previous
        : (result.profiles
            .slice()
            .sort((a, b) => a.name.localeCompare(b.name))[0]?.id ?? ""),
    );
  }
  useEffect(() => {
    reload()
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    if (!code) return;
    const timer = setTimeout(
      () => {
        setCode(null);
        show(
          "Pairing code expired. Generate a new code to pair a phone.",
        );
      },
      Math.max(0, code.expires - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [code]);
  async function run<T = unknown>(payload: Record<string, unknown>) {
    if (working.current) return null;
    working.current = true;
    setBusy(true);
    try {
      const result = await api<T>("personal-mix/v1/manage", {
        ...target,
        owner: owner.current,
        ...payload,
      });
      try {
        await reload();
      } catch (e) {
        setError(
          `Operation completed, but profiles could not be refreshed: ${(e as Error).message}`,
        );
      }
      return result;
    } catch (e) {
      setError((e as Error).message);
      return null;
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  function selectMember(id: string) {
    setSelected(id);
    setStep("takes");
    setSelectedMix("");
    setMixSearch("");
  }
  async function pairPhone() {
    const r = await run<PairCode>({
      action: "pair-code",
    });
    if (!r) return;
    const origins = r.origins ?? [];
    setAddressIndex(0);
    setCode({
      code: r.code,
      expires: Date.now() + r.expires_in * 1000,
      name: profile?.name ?? "",
      origins,
      qr: r.studio_id && origins.length ? JSON.stringify({
        type: "xr18-studio-pair", version: 1, studio_id: r.studio_id, origins, code: r.code,
      }) : "",
    });
  }
  const pairingAddress = code?.origins[addressIndex] ?? location.origin;
  async function copyPairingAddress() {
    try {
      await navigator.clipboard.writeText(pairingAddress);
      show("Address copied.");
    } catch {
      show("Select the address to copy it.");
    }
  }
  return (
    <>
      <div className="page-title">
        <div>
          <span className="eyebrow">PERSONAL MIX LIBRARY</span>
          <h1>Member profiles</h1>
        </div>
        <div className="actions">
          <button
            disabled={busy || loading}
            onClick={async () => {
              setBusy(true);
              setPreview(null);
              try {
                await reload();
              } catch (e) {
                setError((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <RefreshCw size={16} /> Refresh
          </button>
          <button
            className="primary"
            disabled={busy || loading}
            onClick={() => {
              setEdit({
                action: "create",
                profile: "",
                revision: "",
                name: "",
              });
            }}
          >
            <Plus size={16} /> New member
          </button>
        </div>
      </div>
      {unavailable.length > 0 && (
        <div className="error-text" role="alert">
          Studio could not read these member profiles. Keep the originals and
          check the backup before replacing them.
          {unavailable.map((id) => (
            <div key={id}><code style={{ overflowWrap: "anywhere" }}>{id}</code></div>
          ))}
        </div>
      )}
      <div
        className={`library-layout member-library mobile-step-${step}`}
        aria-busy={busy || loading}
      >
        <nav className="mobile-breadcrumb" aria-label="Member selection">
          <button onClick={() => setStep("sessions")}>Members</button>
          <button disabled={!profile} onClick={() => setStep("takes")}>
            {view === "phones" ? "Phones" : "Mixes"}
          </button>
          <button disabled={!mix} onClick={() => setStep("detail")}>
            Details
          </button>
        </nav>
        <section className="session-list member-list" aria-label="Members">
          <div className="section-heading">
            <h2>Members</h2>
            <span>{profiles.length}</span>
          </div>
          <input
            className="session-search"
            aria-label="Find member"
            placeholder="Find member…"
            value={memberSearch}
            onChange={(e) => setMemberSearch(e.target.value)}
          />
          {members.map((p) => (
            <button
              key={p.id}
              disabled={busy}
              className={p.id === selected ? "chosen" : ""}
              aria-pressed={p.id === selected}
              onClick={() => selectMember(p.id)}
            >
              <Users size={17} />
              <span>
                <strong>{p.name}</strong>
                <small>
                  {p.mixes.length} {p.mixes.length === 1 ? "mix" : "mixes"} ·{" "}
                  {phoneCount(
                    pairings.filter((phone) => phone.profile === p.id).length,
                  )}
                </small>
              </span>
            </button>
          ))}
          {!members.length && (
            <p className="hint">
              {loading
                ? "Loading members…"
                : profiles.length
                  ? "No matching members."
                  : unavailable.length
                    ? "No readable profiles. Refresh after recovery."
                    : "Create a member to start their mix library."}
            </p>
          )}
        </section>
        <section
          className="take-list member-mixes"
          aria-label={profile ? `${profile.name} library` : "Member library"}
        >
          {profile ? (
            <>
              <div className="section-heading">
                <div>
                  <span className="eyebrow">MEMBER</span>
                  <h2>{profile.name}</h2>
                </div>
                <div className="actions">
                  <button
                    disabled={busy}
                    aria-label="Rename member"
                    title="Rename member"
                    onClick={() => {
                      setEdit({
                        ...target,
                        action: "rename-profile",
                        name: profile.name,
                      });
                    }}
                  >
                    <Pencil size={16} />
                  </button>
                  <button
                    disabled={busy}
                    aria-label="Delete member"
                    title="Delete member"
                    onClick={() => {
                      setRemove({
                        ...target,
                        action: "delete-profile",
                        name: profile.name,
                      });
                    }}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
              <nav
                className="workspace-tabs member-tabs"
                aria-label="Member views"
              >
                <button
                  aria-pressed={view === "mixes"}
                  onClick={() => setView("mixes")}
                >
                  Saved mixes <span>{profile.mixes.length}</span>
                </button>
                <button
                  aria-pressed={view === "phones"}
                  onClick={() => setView("phones")}
                >
                  Paired phones <span>{phones.length}</span>
                </button>
              </nav>
              {view === "mixes" ? (
                <>
                  <div className="searchbar">
                    <Search size={17} />
                    <input
                      aria-label="Search saved mixes"
                      placeholder="Search saved mixes…"
                      value={mixSearch}
                      onChange={(e) => setMixSearch(e.target.value)}
                    />
                    {mixSearch && (
                      <button
                        aria-label="Clear mix search"
                        className="icon"
                        onClick={() => setMixSearch("")}
                      >
                        <X size={15} />
                      </button>
                    )}
                    <select
                      aria-label="Sort saved mixes"
                      value={sort}
                      onChange={(e) => setSort(e.target.value)}
                    >
                      <option value="name">Name</option>
                      <option value="groups">Groups</option>
                    </select>
                  </div>
                  <div
                    className="table-scroll"
                    role="region"
                    aria-label="Saved mixes"
                    tabIndex={0}
                  >
                    <table>
                      <thead>
                        <tr>
                          <th>Mix</th>
                          <th>Inputs</th>
                          <th>Groups</th>
                          <th>More Me</th>
                        </tr>
                      </thead>
                      <tbody>
                        {mixes.map((m) => (
                          <tr
                            key={m.id}
                            className={mix?.id === m.id ? "chosen" : ""}
                          >
                            <td>
                              <button
                                aria-pressed={mix?.id === m.id}
                                disabled={busy}
                                onClick={() => {
                                  setSelectedMix(m.id);
                                  setStep("detail");
                                }}
                              >
                                <AudioLines size={17} />
                                {m.name}
                              </button>
                            </td>
                            <td>{m.mix.inputNames.length}</td>
                            <td>{m.mix.groups.length}</td>
                            <td>
                              <span className="member-balance">
                                {balanceText(m.mix.controls.balance)}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {!mixes.length && (
                    <div className="member-empty">
                      <AudioLines size={30} />
                      <h3>
                        {mixSearch
                          ? "No matching mixes"
                          : "Their mixes live here"}
                      </h3>
                      <p>
                        {mixSearch
                          ? "Try another name or clear the search."
                          : "In XR Personal Mix, open Mixes → Studio to upload a current or local mix to this member’s profile."}
                      </p>
                      {!mixSearch && (
                        <button disabled={busy} onClick={pairPhone}>
                          <Smartphone size={16} />
                          Pair a phone
                        </button>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <>
                  <div className="member-phone-heading">
                    <p className="hint">
                      Phones with access to this member’s saved mixes.
                    </p>
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={pairPhone}
                    >
                      <Plus size={16} />
                      Pair a phone
                    </button>
                  </div>
                  {phones.length ? (
                    <div
                      className="table-scroll"
                      role="region"
                      aria-label="Paired phones"
                      tabIndex={0}
                    >
                      <table>
                        <thead>
                          <tr>
                            <th>Device</th>
                            <th>Paired</th>
                            <th>Access</th>
                          </tr>
                        </thead>
                        <tbody>
                          {phones.map((p) => (
                            <tr key={p.id}>
                              <td>
                                <Smartphone size={16} /> {p.device}
                              </td>
                              <td>
                                {Number.isNaN(Date.parse(p.at))
                                  ? "—"
                                  : new Date(p.at).toLocaleDateString()}
                              </td>
                              <td>
                                <label>
                                  <input type="checkbox" checked={p.showtime_control === true} disabled={busy}
                                    onChange={(event) => void run({action: "showtime-access", pairing: p.id, allowed: event.target.checked})} />
                                  Can control Showtime
                                </label>
                                <button
                                  disabled={busy}
                                  onClick={() => {
                    setRemove({
                                      ...target,
                                      action: "revoke",
                                      id: p.id,
                                      name: p.device,
                                    });
                                  }}
                                >
                                  Revoke…
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <ShowtimePresets />
                    </div>
                  ) : (
                    <div className="member-empty">
                      <Smartphone size={30} />
                      <h3>No paired phones</h3>
                      <p>
                        Generate a code for {profile.name}, then enter it in the
                        Studio area of XR Personal Mix.
                      </p>
                    </div>
                  )}
                </>
              )}
            </>
          ) : (
            <div className="member-empty">
              <Users size={32} />
              <h2>
                {loading
                  ? "Loading profiles…"
                  : "A home for every member’s mixes"}
              </h2>
              <p>
                Create member profiles, pair their phones and keep their saved
                personal mixes together.
              </p>
            </div>
          )}
        </section>
        <aside
          className="take-detail member-detail"
          aria-label="Selected mix details"
        >
          {view === "mixes" && mix && profile ? (
            <>
              <span className="eyebrow">SELECTED MIX</span>
              <h2>{mix.name}</h2>
              <p className="member-detail-subtitle">
                {profile.name} · {mix.mix.inputNames.length} inputs ·{" "}
                {mix.mix.groups.length} groups
              </p>
              <label className="member-destination">
                Recall destination
                <select
                  aria-label="Recall destination"
                  value={dest}
                  disabled={busy}
                  onChange={(e) => {
                    setDest(e.target.value);
                    setPreview(null);
                  }}
                >
                  {[1, 2, 3, 4, 5, 6].map((d) => (
                    <option key={d} value={String(d)}>
                      Aux {d}
                      {destinations[String(d)]
                        ? ` · ${destinations[String(d)]}`
                        : ""}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="primary wide"
                disabled={busy}
                onClick={async () => {
                  const r = await run<Preview>({
                    action: "preview",
                    id: mix.id,
                    destination: dest,
                  });
                  if (r) {
                    setPreview({
                      ...r,
                      profile: selected,
                      applyEq: !!r.output_eq?.available && String(r.output_eq.sourceBus) === r.destination,
                    });
                  }
                }}
              >
                <AudioLines size={17} />
                Preview recall…
              </button>
              <div className="actions">
                <button
                  disabled={busy}
                  onClick={() => {
                    setEdit({
                      ...target,
                      action: "rename",
                      id: mix.id,
                      name: mix.name,
                    });
                  }}
                >
                  <Pencil size={15} />
                  Rename
                </button>
                <button
                  disabled={busy}
                  onClick={() => {
                    setRemove({
                      ...target,
                      action: "delete",
                      id: mix.id,
                      name: mix.name,
                    });
                  }}
                >
                  <Trash2 size={15} />
                  Delete…
                </button>
              </div>
              <SavedPersonalMixDetails
                key={`${profile.id}/${mix.id}`}
                mix={mix.mix}
              />
              <p className="hint">
                Edit personal groups and More Me on the phone. Recall uses the
                saved sends and keeps the Aux master volume.
              </p>
            </>
          ) : (
            <>
              <span className="eyebrow">MEMBER PROFILE</span>
              <h2>{profile?.name ?? "Select a member"}</h2>
              <p>
                {profile
                  ? `${profile.mixes.length} saved ${profile.mixes.length === 1 ? "mix" : "mixes"} · ${phoneCount(phones.length)} paired`
                  : "Choose a member to browse their saved mixes and phone access."}
              </p>
              {profile && (
                <>
                  <button
                    className="primary wide"
                    disabled={busy}
                    onClick={pairPhone}
                  >
                    <Smartphone size={17} />
                    Pair a phone
                  </button>
                  <p className="hint">
                    Use Mixes → Studio in XR Personal Mix. Pairing and saving do
                    not change the live mix.
                  </p>
                  {view === "mixes" && (
                    <p className="hint">
                      Select a saved mix to inspect its personal settings and
                      preview a recall.
                    </p>
                  )}
                </>
              )}
            </>
          )}
        </aside>
      </div>
      {code && (
        <Modal
          title={`Pair a phone for ${code.name}`}
          onClose={() => { if (!busy) setCode(null); }}
        >
          {code.qr && <p>Scan this code in XR Personal Mix when you open <strong>Showtime</strong> or choose <strong>Pair with Studio</strong>.</p>}
          <div className="member-pair-options">
            {code.qr && <QRCodeSVG className="member-pair-qr" value={code.qr} size={236}
              level="M" marginSize={4} title="Scan to pair with Studio" />}
            <div className="member-pair-manual">
              {code.qr && <strong>Manual entry</strong>}
              <label>
                Studio address
                <input readOnly value={pairingAddress} onFocus={(event) => event.currentTarget.select()} />
              </label>
              {code.origins.length > 1 && <select aria-label="Choose a Studio address" value={addressIndex}
                onChange={(event) => setAddressIndex(Number(event.target.value))}>
                {code.origins.map((origin, index) => <option value={index} key={origin}>{origin}</option>)}
              </select>}
              <button type="button" onClick={() => void copyPairingAddress()}>Copy address</button>
              <div className="member-pair-code">
                <span className="eyebrow">PAIRING CODE</span>
                <strong>{code.code}</strong>
              </div>
            </div>
          </div>
          <p className="hint">
            Single use. Expires five minutes after generation. The phone will
            have access to {code.name}’s saved mixes.
          </p>
          <div className="dialog-actions">
            <button disabled={busy} onClick={() => void pairPhone()}>Generate new code</button>
            <button className="primary" disabled={busy} onClick={() => setCode(null)}>
              Done
            </button>
          </div>
        </Modal>
      )}
      {preview && (
        <Modal
          title={`Recall ${preview.name}`}
          onClose={() => !busy && setPreview(null)}
        >
          <div className="member-recall-target">
            <span className="eyebrow">RECALL DESTINATION</span>
            <h3>
              Aux {preview.destination} · {preview.label}
            </h3>
            <p>{preview.identity}</p>
          </div>
          <p>
            Review sends by input number. The Aux master volume stays unchanged.
          </p>
          {preview.output_eq && (
            <div>
              <p>
                Saved EQ from Aux {preview.output_eq.sourceBus} · {preview.output_eq.mode}
                {preview.output_eq.enabled ? " · On" : " · Bypassed"}
              </p>
              {!preview.output_eq.available ? (
                <p>Studio could not read this output’s EQ. You can still recall the levels.</p>
              ) : String(preview.output_eq.sourceBus) === preview.destination ? (
                <p>Apply will restore the saved EQ on this Aux.</p>
              ) : (
                <label>
                  <input
                    type="checkbox"
                    checked={preview.applyEq}
                    disabled={busy}
                    onChange={(event) => setPreview({ ...preview, applyEq: event.target.checked })}
                  />{" "}
                  Apply saved EQ to Aux {preview.destination}
                </label>
              )}
            </div>
          )}
          <div
            className="table-scroll"
            role="region"
            aria-label="Recall level comparison"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th>Input</th>
                  <th>Current</th>
                  <th>Saved</th>
                </tr>
              </thead>
              <tbody>
                {preview.levels.map((v, i) => (
                  <tr key={i}>
                    <td>
                      {i + 1}. {preview.current[i]}
                      {preview.current[i] !== preview.names[i] && (
                        <strong className="member-name-change">
                          Saved as {preview.names[i]}
                        </strong>
                      )}
                    </td>
                    <td>{dbText(preview.before[i])}</td>
                    <td>{dbText(v)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="dialog-actions">
            <button disabled={busy} onClick={() => setPreview(null)}>
              Cancel
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={async () => {
                const p = preview;
                setPreview(null);
                const r = await run<{ eq_applied: boolean }>({
                  action: "apply",
                  profile: p.profile,
                  id: p.id,
                  destination: p.destination,
                  token: p.token,
                  revision: p.revision,
                  apply_eq: p.applyEq,
                });
                if (r)
                  show(
                    `Recalled ${p.name} to Aux ${p.destination} · ${p.label}${r.eq_applied ? " with saved EQ" : ""}.`,
                  );
              }}
            >
              Apply to Aux {preview.destination}
            </button>
          </div>
        </Modal>
      )}
      {edit && (
        <Modal
          title={
            edit.action === "create"
              ? "New member"
              : edit.action === "rename-profile"
                ? "Rename member"
                : "Rename saved mix"
          }
          onClose={() => !busy && setEdit(null)}
        >
          <form
            className="member-edit-form"
            onSubmit={async (e) => {
              e.preventDefault();
              const r = await run<Profile>(edit);
              if (r) {
                if (edit.action === "create") {
                  selectMember(r.id);
                  setMemberSearch("");
                  setView("mixes");
                }
                setEdit(null);
              }
            }}
          >
            <label>
              {edit.action === "rename" ? "Mix name" : "Member name"}
              <input
                required
                maxLength={edit.action === "rename" ? 40 : 80}
                value={edit.name}
                onChange={(e) => setEdit({ ...edit, name: e.target.value })}
              />
            </label>
            <div className="dialog-actions">
              <button
                type="button"
                disabled={busy}
                onClick={() => setEdit(null)}
              >
                Cancel
              </button>
              <button className="primary" disabled={busy || !edit.name.trim()}>
                {edit.action === "create" ? "Create member" : "Save name"}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {remove && (
        <Modal
          title={`${remove.action === "revoke" ? "Revoke access for" : "Delete"} ${remove.name}?`}
          onClose={() => !busy && setRemove(null)}
        >
          <p>
            {remove.action === "revoke"
              ? "This phone will lose access to this member’s Studio profile. Its direct mixer control continues."
              : remove.action === "delete-profile"
                ? "This removes the member’s saved mixes and revokes their paired phones. The live mixer levels stay unchanged."
                : "This removes the saved mix from this member’s profile. The live mixer levels stay unchanged."}
          </p>
          <div className="dialog-actions">
            <button disabled={busy} onClick={() => setRemove(null)}>
              Cancel
            </button>
            <button
              className="danger"
              disabled={busy}
              onClick={async () => {
                if (await run({ ...remove, pairing: remove.id })) {
                  setRemove(null);
                  show(
                    remove.action === "revoke"
                      ? `Revoked ${remove.name}’s Studio access.`
                      : `Deleted ${remove.name}.`,
                  );
                }
              }}
            >
              {remove.action === "revoke" ? "Revoke access" : "Delete"}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
