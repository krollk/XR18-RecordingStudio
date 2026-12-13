import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApp } from "./store";
import { api, time } from "./api";
import type { Take, Selection, Annotations, Revision, CommitCandidate } from "./types";
import { EditHistory } from "./EditHistory";
import { Modal } from "./Modal";
type Playlist = { name: string; entries: Selection[] };
type Trash = {
  id: string;
  session: string;
  take?: string;
  bytes: number;
  deleted_at: string;
};
type Catalog = Revision & {
  takes: Take[];
  playlists: Playlist[];
  trash: Trash[];
};
type Recovery = {
  session: string;
  take: string;
  generation: string;
  seconds: number;
  channels: unknown[];
  aligned_trim: boolean;
  trimmed_frames?: number;
  incomplete_tail?: boolean;
};
export function LibraryTools({
  mode,
  revision,
  currentSession = "",
  initialQuery = "",
}: {
  mode: "find" | "recovery";
  revision: number;
  currentSession?: string;
  initialQuery?: string;
}) {
  const {
      status: s,
      connected,
      busy,
      run,
      setError,
      setPrefs,
      reloadVersion,
    } = useApp(),
    navigate = useNavigate();
  const [data, setData] = useState<Catalog>({
      takes: [],
      playlists: [],
      trash: [],
      revision: "",
      can_undo: false,
      can_redo: false,
      history: [],
    }),
    [query, setQuery] = useState(initialQuery),
    [favourites, setFavourites] = useState(false),
    [version, setVersion] = useState(0),
    [listName, setListName] = useState(""),
    [newName, setNewName] = useState("");
  const [rescan, setRescan] = useState("");
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [readError, setReadError] = useState("");
  const [scope, setScope] = useState("all");
  const [catalogView, setCatalogView] = useState("recordings");
  const [edit, setEdit] = useState<Take | null>(null),
    [tags, setTags] = useState("");
  const [choice, setChoice] = useState<{ take: Take; candidate: CommitCandidate } | null>(null);
  const [recover, setRecover] = useState<Recovery | null>(null),
    [purge, setPurge] = useState<(Trash & { token: string }) | null>(null);
  const frozen = !connected || !!busy || s?.state !== "idle";
  useEffect(() => setEdit(null), [reloadVersion]);
  useEffect(() => {
    let valid = true;
    setLoading(true);
    setReadError("");
    api<Catalog>("library", {})
      .then((d) => {
        if (valid) {
          setData(d);
          setLoaded(true);
        }
      })
      .catch((e) => {
        if (valid) {
          setReadError(e.message);
          setError(e.message);
        }
      })
      .finally(() => {
        if (valid) setLoading(false);
      });
    return () => {
      valid = false;
    };
  }, [
    revision,
    version,
    reloadVersion,
    s?.library_change?.at,
    s?.loaded?.take,
  ]);
  const selected = data.playlists.find((p) => p.name === listName);
  const refresh = () => setVersion((v) => v + 1);
  async function lists(next: Playlist[]) {
    const r = await run<Revision & { playlists: Playlist[] }>("playlists", {
      playlists: next,
      revision: data.revision,
    });
    if (r) {
      setData({ ...data, ...r });
      refresh();
    }
  }
  async function open(t: Selection) {
    if (await run("load", t)) {
      setPrefs((p) => ({
        ...p,
        selection: { session: t.session, take: t.take },
      }));
      navigate("/soundcheck");
    }
  }
  async function annotate(t: Take, value: Annotations) {
    if (
      await run("annotations", {
        session: t.session,
        take: t.take,
        generation: t.generation,
        annotations: value,
      })
    ) {
      refresh();
      return true;
    }
    return false;
  }
  const found = data.takes.filter(
    (t) =>
      t.status === "complete" &&
      (scope === "all" || t.session === currentSession) &&
      (!favourites || t.annotations?.favourite) &&
      `${t.session} ${t.take} ${t.annotations?.notes || ""} ${(t.annotations?.tags || []).join(" ")}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const missing = (entry: Selection) =>
    !data.takes.some(
      (t) =>
        t.session === entry.session &&
        t.take === entry.take &&
        t.status === "complete",
    );
  return (
    <>
      <div className="section-heading">
        <h2>
          {mode === "find"
            ? "Find recordings & build playlists"
            : "Trash & recording recovery"}
        </h2>
        <button disabled={!!busy} onClick={refresh}>
          Refresh
        </button>
      </div>
      {loading && (
        <p role="status">
          {loaded ? "Refreshing recordings…" : "Reading recordings…"}
        </p>
      )}
      {readError && (
        <p className="notice" role="alert">
          Recordings could not be refreshed.{" "}
          {loaded
            ? "Showing the previous results."
            : "No result has been confirmed yet."}{" "}
          <button onClick={refresh}>Try reading again</button>
        </p>
      )}
      {mode === "find" && (
        <nav
          className="workspace-tabs catalog-mobile-tabs"
          aria-label="Catalog workspace"
        >
          <button
            aria-pressed={catalogView === "recordings"}
            onClick={() => setCatalogView("recordings")}
          >
            Recordings
          </button>
          <button
            aria-pressed={catalogView === "playlists"}
            onClick={() => setCatalogView("playlists")}
          >
            Playlists{listName ? ` · ${listName}` : ""}
          </button>
        </nav>
      )}
      {mode === "find" ? (
        <div className={`catalog-layout catalog-view-${catalogView}`}>
          <section>
            <label>
              Search scope
              <select value={scope} onChange={(e) => setScope(e.target.value)}>
                <option value="all">All sessions</option>
                <option value="session" disabled={!currentSession}>
                  This session{currentSession ? ` · ${currentSession}` : ""}
                </option>
              </select>
            </label>
            <div className="catalog-search">
              <label>
                Search recordings
                <input
                  type="search"
                  placeholder="Take, session, notes or tag"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={favourites}
                  onChange={(e) => setFavourites(e.target.checked)}
                />
                Favourites only
              </label>
            </div>
            <div className="catalog-results">
              {found.map((t) => (
                <article key={t.session + "/" + t.take}>
                  <div>
                    <strong>{t.take}</strong>
                    <p>
                      {t.session} · {time(t.frames / t.sample_rate)} ·{" "}
                      {t.channels.length} tracks
                    </p>
                    <small>{t.annotations?.tags?.join(" · ")}</small>
                    <p className="note-excerpt">{t.annotations?.notes}</p>
                  </div>
                  <div className="actions">
                    <button
                      disabled={frozen}
                      aria-label={`Favourite ${t.session} ${t.take}`}
                      aria-pressed={!!t.annotations?.favourite}
                      onClick={() =>
                        annotate(t, {
                          ...t.annotations,
                          favourite: !t.annotations?.favourite,
                        })
                      }
                    >
                      {t.annotations?.favourite ? "★" : "☆"}
                    </button>
                    <button
                      disabled={frozen}
                      onClick={() => {
                        setEdit(t);
                        setTags((t.annotations?.tags || []).join(", "));
                      }}
                    >
                      Tags & notes
                    </button>
                    <button disabled={frozen} onClick={() => open(t)}>
                      Open in Soundcheck
                    </button>
                    <button
                      disabled={frozen || !selected}
                      onClick={() =>
                        lists(
                          data.playlists.map((p) =>
                            p === selected
                              ? {
                                  ...p,
                                  entries: [
                                    ...p.entries,
                                    { session: t.session, take: t.take },
                                  ],
                                }
                              : p,
                          ),
                        )
                      }
                    >
                      Add to playlist
                    </button>
                  </div>
                </article>
              ))}
              {!loading && !readError && loaded && !found.length && (
                <p className="empty">No matching recordings.</p>
              )}
            </div>
          </section>
          <section className="playlist-panel">
            <h2>Playlists</h2>
            <EditHistory
              value={data}
              disabled={frozen}
              onReload={refresh}
              onAction={async (action) => {
                const r = await run<Revision & { playlists: Playlist[] }>(
                  "playlists",
                  { action, revision: data.revision },
                );
                if (r) setData({ ...data, ...r });
              }}
            />
            <label>
              Current playlist
              <select
                value={listName}
                onChange={(e) => setListName(e.target.value)}
              >
                <option value="">Choose playlist</option>
                {data.playlists.map((p) => (
                  <option key={p.name}>{p.name}</option>
                ))}
              </select>
            </label>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (!newName.trim()) return;
                const name = newName.trim();
                if (
                  await run("playlists", {
                    revision: data.revision,
                    playlists: [...data.playlists, { name, entries: [] }],
                  })
                ) {
                  setListName(name);
                  setNewName("");
                  refresh();
                }
              }}
            >
              <label>
                New playlist
                <input
                  value={newName}
                  maxLength={80}
                  onChange={(e) => setNewName(e.target.value)}
                />
              </label>
              <button disabled={frozen || !newName.trim()}>
                Create playlist
              </button>
            </form>
            {selected && (
              <>
                <p className="hint">
                  Open each take when ready. Playlists never start audio
                  automatically.
                </p>
                {selected.entries.map((entry, i) => (
                  <article className="playlist-entry" key={i}>
                    <strong>
                      {i + 1}. {entry.take}
                    </strong>
                    <small>
                      {entry.session}
                      {missing(entry) ? " · unavailable or in Trash" : ""}
                    </small>
                    <div className="actions">
                      <button
                        disabled={frozen || missing(entry)}
                        onClick={() => open(entry)}
                      >
                        Open
                      </button>
                      {[-1, 1].map((d) => (
                        <button
                          key={d}
                          aria-label={`${d < 0 ? "Move up" : "Move down"} playlist item ${i + 1}`}
                          disabled={
                            frozen ||
                            i + d < 0 ||
                            i + d >= selected.entries.length
                          }
                          onClick={() => {
                            const entries = [...selected.entries];
                            [entries[i], entries[i + d]] = [
                              entries[i + d],
                              entries[i],
                            ];
                            void lists(
                              data.playlists.map((p) =>
                                p === selected ? { ...p, entries } : p,
                              ),
                            );
                          }}
                        >
                          {d < 0 ? "↑" : "↓"}
                        </button>
                      ))}
                      <button
                        disabled={frozen}
                        onClick={() =>
                          lists(
                            data.playlists.map((p) =>
                              p === selected
                                ? {
                                    ...p,
                                    entries: p.entries.filter(
                                      (_, j) => j !== i,
                                    ),
                                  }
                                : p,
                            ),
                          )
                        }
                      >
                        Remove
                      </button>
                    </div>
                  </article>
                ))}
                <button
                  disabled={frozen}
                  onClick={() =>
                    lists(data.playlists.filter((p) => p !== selected))
                  }
                >
                  Remove playlist
                </button>
              </>
            )}
          </section>
        </div>
      ) : (
        <div className="catalog-layout">
          <section>
            <h2>
              Trash <span>{loaded ? data.trash.length : "…"}</span>
            </h2>
            <p className="hint">
              Audio stays on the drive until permanently deleted. Restore
              returns a folder to its original location.
            </p>
            {data.trash.map((t) => (
              <article className="trash-item" key={t.id}>
                <strong>
                  {t.session}
                  {t.take ? ` / ${t.take}` : " · whole session"}
                </strong>
                <p>
                  {(t.bytes / 1e9).toFixed(3)} GB ·{" "}
                  {new Date(t.deleted_at).toLocaleString()}
                </p>
                <div className="actions">
                  <button
                    disabled={frozen}
                    onClick={async () => {
                      if (await run("restore-trash", { id: t.id })) refresh();
                    }}
                  >
                    Restore
                  </button>
                  <button
                    className="danger"
                    disabled={frozen}
                    onClick={async () => {
                      const r = await run<{ token: string }>("prepare-purge", {
                        id: t.id,
                      });
                      if (r) setPurge({ ...t, token: r.token });
                    }}
                  >
                    Delete permanently…
                  </button>
                </div>
              </article>
            ))}
            {!loading && !readError && loaded && !data.trash.length && (
              <p>Trash is empty.</p>
            )}
          </section>
          <section>
            {data.takes.filter((t) => t.status === "uncertain").map((t) => (
              <article className="trash-item" key={JSON.stringify([t.session, t.take])}>
                <h2>Interrupted save</h2>
                <strong>{t.session} / {t.take}</strong>
                <p>Choose a verified version to reopen this take. Both versions stay on disk.</p>
                {t.candidates?.map((c) => (
                  <div key={c.generation}>
                    <p>
                      {c.role === "new" ? "New" : "Previous"} · {c.channels} tracks ·{" "}
                      {time(c.frames / c.sample_rate)} · {c.verified ? "Verified" : c.error || "Cannot verify"}
                    </p>
                    <button
                      disabled={frozen || !t.transaction || !c.verified}
                      onClick={() => setChoice({ take: t, candidate: c })}
                    >
                      Use {c.role} recording
                    </button>
                  </div>
                ))}
                {!t.candidates?.some((c) => c.verified) && (
                  <p role="alert">No verified copy. Preserve the drive and check the backup.</p>
                )}
              </article>
            ))}
            <h2>Incomplete and retained recordings</h2>
            <p>After freeing space, stop and disarm. Rescan to find attempts that could not save their final status.</p>
            <button disabled={frozen || !!s?.active || !!s?.armed || !s?.engine_online}
              onClick={async () => {
                setRescan("");
                const result = await run<{recovered:number; pending:number}>("rescan", {});
                if (result) {
                  setRescan(result.recovered + " newly marked incomplete. " +
                    (result.pending ? result.pending + " unresolved. Keep the drive and check available space." : "Rescan complete."));
                  refresh();
                }
              }}>
              Rescan interrupted takes
            </button>
            <p role="status">{rescan}</p>
            <p className="hint">
              Recovery copies the usable, aligned audio to a new take. Originals
              and any previous saved recording remain untouched.
            </p>
            {data.takes.flatMap((t) =>
              (t.attempts || []).map((a) => (
                <article className="trash-item" key={a.generation}>
                  <strong>
                    {t.session} / {t.take}
                  </strong>
                  <p>{a.status === "retained" ? "Retained recording" : a.error || "Recording was not finalised"}</p>
                  <small>{a.generation}</small>
                  <button
                    disabled={frozen}
                    onClick={async () => {
                      const r = await run<Recovery>("recovery-info", {
                        session: t.session,
                        take: t.take,
                        generation: a.generation,
                      });
                      if (r) setRecover(r);
                    }}
                  >
                    Inspect recoverable audio
                  </button>
                </article>
              )),
            )}
            {!loading &&
              !readError &&
              loaded &&
              !data.takes.some((t) => t.status === "uncertain" || t.attempts?.length) && (
                <p>No incomplete recordings found.</p>
              )}
          </section>
        </div>
      )}
      {edit && (
        <Modal title="Tags & take notes" onClose={() => setEdit(null)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (
                await annotate(edit, {
                  ...edit.annotations,
                  tags: tags
                    .split(",")
                    .map((t) => t.trim())
                    .filter(Boolean),
                })
              )
                setEdit(null);
            }}
          >
            <p>
              {edit.session} / {edit.take}
            </p>
            <label>
              Tags, separated by commas
              <input value={tags} onChange={(e) => setTags(e.target.value)} />
            </label>
            <label>
              Notes
              <textarea
                maxLength={10000}
                value={edit.annotations?.notes || ""}
                onChange={(e) =>
                  setEdit({
                    ...edit,
                    annotations: { ...edit.annotations, notes: e.target.value },
                  })
                }
              />
            </label>
            <div className="actions">
              <button type="button" onClick={() => setEdit(null)}>
                Cancel
              </button>
              <button disabled={frozen}>Save</button>
            </div>
          </form>
        </Modal>
      )}
      {choice && (
        <Modal title="Choose the active version?" onClose={() => setChoice(null)}>
          <p>{choice.take.session} / {choice.take.take}</p>
          <p>
            Use the {choice.candidate.role} recording ({time(choice.candidate.frames / choice.candidate.sample_rate)}).
            The other version stays in recovery and can be copied to a new take if usable.
          </p>
          <div className="actions">
            <button onClick={() => setChoice(null)}>Cancel</button>
            <button
              disabled={frozen}
              onClick={async () => {
                const { session, take, transaction } = choice.take;
                await run<Take>("resolve-commit", {
                  session, take, transaction, generation: choice.candidate.generation, confirmed: true,
                });
                setChoice(null);
                refresh();
              }}
            >
              Confirm selection
            </button>
          </div>
        </Modal>
      )}
      {recover && (
        <Modal title="Recover to a new take" onClose={() => setRecover(null)}>
          <p>
            {recover.session} / {recover.take}
          </p>
          <p>
            {recover.channels.length} aligned tracks · {time(recover.seconds)}{" "}
            recoverable audio.
          </p>
          <p>
            {recover.aligned_trim
              ? "Tracks will be trimmed to the shortest usable length to keep them aligned."
              : "All usable track lengths match."}
          </p>
          {!!recover.trimmed_frames && <p>The longest track loses {recover.trimmed_frames} frames in the copy.</p>}
          {recover.incomplete_tail && <p role="alert">A track ends early or has unverified trailing data.
            Only complete frames up to the last usable checkpoint can be copied.</p>}
          <p>A new numbered take will be created in {recover.session}.</p>
          <div className="actions">
            <button onClick={() => setRecover(null)}>Cancel</button>
            <button
              disabled={frozen}
              onClick={async () => {
                const r = await run<Take>("recover-take", {
                  ...recover,
                  confirmed: true,
                });
                if (r) {
                  setRecover(null);
                  refresh();
                }
              }}
            >
              Create recovered take
            </button>
          </div>
        </Modal>
      )}
      {purge && (
        <Modal title="Permanently delete audio?" onClose={() => setPurge(null)}>
          <p>
            {purge.session}
            {purge.take ? ` / ${purge.take}` : " · entire session"}
          </p>
          <p>
            This removes {(purge.bytes / 1e9).toFixed(3)} GB from the drive and
            cannot be undone.
          </p>
          <div className="actions">
            <button onClick={() => setPurge(null)}>Cancel</button>
            <button
              className="danger"
              disabled={frozen}
              onClick={async () => {
                if (
                  await run("purge", {
                    id: purge.id,
                    token: purge.token,
                    confirmed: true,
                  })
                ) {
                  setPurge(null);
                  refresh();
                }
              }}
            >
              Delete permanently
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
