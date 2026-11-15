import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, enc } from "./api";
import { useApp } from "./store";
import { Modal } from "./Modal";
import { EditHistory } from "./EditHistory";
import type {
  ShowDocument,
  Show,
  ShowItem,
  Take,
  Loop,
  Selection,
} from "./types";
const id = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");

export function Shows() {
  const {
      status: s,
      busy,
      connected,
      prefs,
      run,
      setError,
      setPrefs,
      reloadVersion,
    } = useApp(),
    navigate = useNavigate();
  const [data, setData] = useState<ShowDocument | null>(null),
    [version, setVersion] = useState(0);
  const [organizing, setOrganizing] = useState(false);
  const [hideChecked, setHideChecked] = useState(false);
  const [selected, setSelected] = useState(() => {
    try {
      return localStorage.getItem("xr18-show") || "";
    } catch {
      return "";
    }
  });
  const [draft, setDraft] = useState<{
      base: ShowDocument;
      show: Show;
      item?: ShowItem;
      newShow?: boolean;
      newItem?: boolean;
    } | null>(null),
    [deleting, setDeleting] = useState(false);
  const disabled =
    !connected ||
    !!busy ||
    !["idle", "playing", "paused"].includes(s?.state || "");
  useEffect(() => {
    let valid = true;
    api<ShowDocument>("shows", {})
      .then((v) => {
        if (valid) setData(v);
      })
      .catch((e) => {
        if (valid) setError(e.message);
      });
    return () => {
      valid = false;
    };
  }, [version, reloadVersion, s?.library_change?.at]);
  useEffect(() => setDraft(null), [reloadVersion]);
  useEffect(() => {
    try {
      localStorage.setItem("xr18-show", selected);
    } catch {}
  }, [selected]);
  const show = data?.shows.find((x) => x.id === selected);
  async function save(base: ShowDocument, shows: Show[]) {
    const r = await run<ShowDocument>("shows", {
      action: "save",
      revision: base.revision,
      shows,
    });
    if (r) {
      setData(r);
      return true;
    }
    return false;
  }
  function edit(show: Show, item?: ShowItem, newShow = false, newItem = false) {
    if (!data) return;
    setDeleting(false);
    setDraft({
      base: structuredClone(data),
      show: structuredClone(show),
      item: item ? structuredClone(item) : undefined,
      newShow,
      newItem,
    });
  }
  async function open(item: ShowItem) {
    const r = await run<{ selection: Selection; loop: Loop }>("show-section", {
      target: item.target,
    });
    if (r) {
      setPrefs((p) => ({ ...p, selection: r.selection }));
      navigate("/soundcheck", { state: { loop: r.loop } });
    }
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">PREPARE THE SHOW</span>
          <h1>Shows</h1>
          <p>
            Work through each input and passage. Checking an item never starts
            audio.
          </p>
        </div>
        <button
          className="primary"
          disabled={disabled || !data}
          onClick={() =>
            edit(
              { id: id(), name: "", date: "", notes: "", items: [] },
              undefined,
              true,
            )
          }
        >
          New show
        </button>
      </div>
      {data && organizing && (
        <EditHistory
          value={data}
          disabled={disabled}
          onReload={() => setVersion((v) => v + 1)}
          onAction={async (action) => {
            const r = await run<ShowDocument>("shows", {
              action,
              revision: data.revision,
            });
            if (r) setData(r);
          }}
        />
      )}
      <div className="show-selector">
        <label>
          Current show
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
          >
            <option value="">Choose a show</option>
            {data?.shows.map((x) => (
              <option value={x.id} key={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        <button
          aria-pressed={organizing}
          onClick={() => setOrganizing((v) => !v)}
        >
          {organizing ? "Done organizing" : "Organize"}
        </button>
      </div>
      <div
        className={`shows-layout ${organizing ? "organizing" : "operating"}`}
      >
        <section className="show-list" hidden={!organizing}>
          <h2>Shows</h2>
          {data?.shows.map((x) => (
            <button
              key={x.id}
              className={selected === x.id ? "chosen" : ""}
              aria-pressed={selected === x.id}
              onClick={() => setSelected(x.id)}
            >
              <strong>{x.name}</strong>
              <small>
                {x.date || "Date not set"} ·{" "}
                {x.items.filter((i) => i.status === "checked").length}/
                {x.items.length} checked
              </small>
            </button>
          ))}
          {!data?.shows.length && (
            <p className="hint">
              Create a show, then add tasks or import sections from the selected
              recording.
            </p>
          )}
        </section>
        <section className="show-checklist">
          {show && data ? (
            <>
              <div className="section-heading">
                <div>
                  <span className="eyebrow">
                    {show.date || "SHOW CHECKLIST"}
                  </span>
                  <h2>{show.name}</h2>
                </div>
                <div className="actions" hidden={!organizing}>
                  <button disabled={disabled} onClick={() => edit(show)}>
                    Edit show
                  </button>
                  <button
                    disabled={disabled}
                    onClick={() =>
                      edit(
                        {
                          ...show,
                          id: id(),
                          name: show.name.slice(0, 70) + " copy",
                          date: "",
                          items: show.items.map((i) => ({
                            ...i,
                            id: id(),
                            status: "pending",
                          })),
                        },
                        undefined,
                        true,
                      )
                    }
                  >
                    Duplicate
                  </button>
                </div>
              </div>
              <p className="show-notes">{show.notes}</p>
              <p>
                {show.items.filter((i) => i.status === "checked").length}{" "}
                checked ·{" "}
                {show.items.filter((i) => i.status === "issue").length} issues ·{" "}
                {show.items.filter((i) => i.status === "pending").length}{" "}
                remaining
              </p>
              <div className="checklist-progress">
                <progress
                  aria-label="Checklist completion"
                  max={show.items.length || 1}
                  value={
                    show.items.filter((i) => i.status === "checked").length
                  }
                />
                <label className="toggle">
                  <input
                    type="checkbox"
                    checked={hideChecked}
                    onChange={(e) => setHideChecked(e.target.checked)}
                  />
                  Hide checked items
                </label>
              </div>
              <div
                className="actions"
                hidden={!organizing && !!show.items.length}
              >
                <button
                  className="primary"
                  disabled={disabled}
                  onClick={() =>
                    edit(
                      show,
                      { id: id(), name: "", notes: "", status: "pending" },
                      false,
                      true,
                    )
                  }
                >
                  Add checklist item
                </button>
                <button
                  disabled={disabled || !prefs.selection?.take}
                  onClick={async () => {
                    try {
                      const t = await api<Take>(
                        `takes/${enc(prefs.selection!.session)}/${enc(prefs.selection!.take)}`,
                      );
                      const sections = t.annotations.markers.filter(
                        (m) =>
                          m.end_seconds !== undefined &&
                          m.end_seconds - m.seconds >= 0.05,
                      );
                      const ranges = sections.length
                        ? sections
                        : [
                            {
                              name: t.take,
                              seconds: 0,
                              end_seconds: t.frames / t.sample_rate,
                            },
                          ];
                      const items: ShowItem[] = ranges.map((m) => ({
                        id: id(),
                        name: m.name,
                        notes: "",
                        status: "pending",
                        target: {
                          session: t.session,
                          take: t.take,
                          generation: t.generation,
                          start: m.seconds,
                          end: m.end_seconds!,
                        },
                      }));
                      await save(
                        data,
                        data.shows.map((x) =>
                          x.id === show.id
                            ? { ...x, items: [...x.items, ...items] }
                            : x,
                        ),
                      );
                    } catch (e) {
                      setError((e as Error).message);
                    }
                  }}
                >
                  Import selected take’s sections
                </button>
              </div>
              <ol className="checklist-items">
                {show.items.map((item, index) =>
                  hideChecked && item.status === "checked" ? null : (
                    <li
                      key={item.id}
                      className={`checklist-item ${item.status}`}
                    >
                      <div className="checklist-main">
                        <select
                          aria-label={`Status for ${item.name}`}
                          disabled={disabled}
                          value={item.status}
                          onChange={(e) =>
                            save(
                              data,
                              data.shows.map((x) =>
                                x.id === show.id
                                  ? {
                                      ...x,
                                      items: x.items.map((i) =>
                                        i.id === item.id
                                          ? {
                                              ...i,
                                              status: e.target
                                                .value as ShowItem["status"],
                                            }
                                          : i,
                                      ),
                                    }
                                  : x,
                              ),
                            )
                          }
                        >
                          <option value="pending">To check</option>
                          <option value="checked">Checked</option>
                          <option value="issue">Issue</option>
                        </select>
                        <div>
                          <strong>
                            {index + 1}. {item.name}
                          </strong>
                          <p>{item.notes}</p>
                          {item.target && (
                            <small>
                              {item.target.session} / {item.target.take}
                            </small>
                          )}
                        </div>
                      </div>
                      <div className="actions">
                        {item.target && (
                          <button
                            disabled={disabled || s?.state !== "idle"}
                            onClick={() => open(item)}
                          >
                            Open section
                          </button>
                        )}
                        <button
                          hidden={!organizing}
                          disabled={disabled}
                          onClick={() => edit(show, item)}
                        >
                          Edit
                        </button>
                        {[-1, 1].map((n) => (
                          <button
                            key={n}
                            hidden={!organizing}
                            aria-label={`${n < 0 ? "Move up" : "Move down"} ${item.name}`}
                            disabled={
                              disabled ||
                              index + n < 0 ||
                              index + n >= show.items.length
                            }
                            onClick={() => {
                              const items = [...show.items];
                              [items[index], items[index + n]] = [
                                items[index + n],
                                items[index],
                              ];
                              void save(
                                data,
                                data.shows.map((x) =>
                                  x.id === show.id ? { ...x, items } : x,
                                ),
                              );
                            }}
                          >
                            {n < 0 ? "↑" : "↓"}
                          </button>
                        ))}
                      </div>
                    </li>
                  ),
                )}
              </ol>
              {!show.items.length && (
                <p className="empty compact">
                  Add a checklist item, or import the selected take’s sections.
                </p>
              )}
              {hideChecked &&
                show.items.length > 0 &&
                show.items.every((item) => item.status === "checked") && (
                  <p className="empty compact">
                    All items checked.{" "}
                    <button onClick={() => setHideChecked(false)}>
                      Show completed items
                    </button>
                  </p>
                )}
              <p className="hint">
                Open section prepares its saved range in Soundcheck. Stop
                playback first; starting audio remains a separate action.
              </p>
            </>
          ) : (
            <p className="empty">Choose a show to see its checklist.</p>
          )}
        </section>
      </div>
      {draft && (
        <Modal
          title={
            draft.item
              ? draft.newItem
                ? "Add checklist item"
                : "Edit checklist item"
              : draft.newShow
                ? "Create show"
                : "Edit show"
          }
          onClose={() => setDraft(null)}
        >
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              let next = draft.show;
              if (draft.item)
                next = {
                  ...next,
                  items: draft.newItem
                    ? [...next.items, draft.item]
                    : next.items.map((i) =>
                        i.id === draft.item!.id ? draft.item! : i,
                      ),
                };
              const shows = draft.newShow
                ? [...draft.base.shows, next]
                : draft.base.shows.map((x) => (x.id === next.id ? next : x));
              if (await save(draft.base, shows)) {
                setSelected(next.id);
                setDraft(null);
              }
            }}
          >
            <label>
              Name
              <input
                autoFocus
                required
                maxLength={80}
                value={draft.item?.name ?? draft.show.name}
                onChange={(e) =>
                  setDraft(
                    draft.item
                      ? {
                          ...draft,
                          item: { ...draft.item, name: e.target.value },
                        }
                      : {
                          ...draft,
                          show: { ...draft.show, name: e.target.value },
                        },
                  )
                }
              />
            </label>
            {!draft.item && (
              <label>
                Show date
                <input
                  type="date"
                  value={draft.show.date}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      show: { ...draft.show, date: e.target.value },
                    })
                  }
                />
              </label>
            )}
            <label>
              Notes
              <textarea
                maxLength={draft.item ? 2000 : 10000}
                value={draft.item?.notes ?? draft.show.notes}
                onChange={(e) =>
                  setDraft(
                    draft.item
                      ? {
                          ...draft,
                          item: { ...draft.item, notes: e.target.value },
                        }
                      : {
                          ...draft,
                          show: { ...draft.show, notes: e.target.value },
                        },
                  )
                }
              />
            </label>
            {deleting && (
              <p>
                Confirm deletion? This can be undone from the checklist history.
              </p>
            )}
            <div className="actions">
              <button className="primary" disabled={disabled}>
                Save
              </button>
              <button type="button" onClick={() => setDraft(null)}>
                Cancel
              </button>
              {!draft.newShow && !draft.newItem && (
                <button
                  className="danger"
                  type="button"
                  disabled={disabled}
                  onClick={async () => {
                    if (!deleting) {
                      setDeleting(true);
                      return;
                    }
                    const shows = draft.item
                      ? draft.base.shows.map((x) =>
                          x.id === draft.show.id
                            ? {
                                ...x,
                                items: x.items.filter(
                                  (i) => i.id !== draft.item!.id,
                                ),
                              }
                            : x,
                        )
                      : draft.base.shows.filter((x) => x.id !== draft.show.id);
                    if (await save(draft.base, shows)) setDraft(null);
                  }}
                >
                  {" "}
                  {deleting ? "Confirm delete" : "Delete"}
                </button>
              )}
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
