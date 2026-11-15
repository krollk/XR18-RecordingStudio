import {
  Fragment,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { GripVertical } from "lucide-react";
import { groupDropIndex, moveGroup } from "./group-order";
import type { RoomGroup } from "./types";

type Drag = {
  id: string;
  index: number;
  mode: "pointer" | "keyboard";
  pointer: number;
  startX: number;
  startY: number;
  x: number;
  y: number;
  active: boolean;
  bank: HTMLElement;
  button: HTMLButtonElement;
};

/** Reordering starts only on the grip. Faders never receive its pointer gesture. */
export function GroupOrder({
  groups,
  disabled,
  context,
  onReorder,
  children,
}: {
  groups: RoomGroup[];
  disabled: boolean;
  context: string;
  onReorder: (groups: RoomGroup[]) => Promise<boolean>;
  children: (group: RoomGroup, handle: ReactNode) => ReactNode;
}) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const [announcement, announce] = useState("");
  const session = useRef<Drag | null>(null),
    frame = useRef(0),
    suppressClick = useRef(false);
  const instructions = useId();
  const latest = useRef({ groups, disabled, onReorder });
  latest.current = { groups, disabled, onReorder };
  const signature = groups.map((g) => g.id).join("\0");
  const movable = groups.filter((g) => g.id !== "ungrouped");
  function clear() {
    cancelAnimationFrame(frame.current);
    session.current = null;
    setDrag(null);
  }
  useEffect(() => {
    if (session.current) {
      clear();
      announce("Group move cancelled.");
    }
  }, [context, disabled, signature]);
  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current);
      session.current = null;
    },
    [],
  );

  function update(s: Drag) {
    const others = Array.from(
      s.bank.querySelectorAll<HTMLElement>("[data-group-id]"),
    ).filter(
      (e) => e.dataset.groupId !== s.id && e.dataset.groupId !== "ungrouped",
    );
    s.index = groupDropIndex(
      others.map((e) => {
        const r = e.getBoundingClientRect();
        return r.x + r.width / 2;
      }),
      s.x,
    );
    setDrag({ ...s });
  }
  function scroll() {
    const s = session.current;
    if (!s || !s.active || s.mode !== "pointer") return;
    const r = s.bank.getBoundingClientRect(),
      edge = 40;
    const speed =
      s.x < r.left + edge
        ? -Math.min(14, (r.left + edge - s.x) / 3)
        : s.x > r.right - edge
          ? Math.min(14, (s.x - r.right + edge) / 3)
          : 0;
    if (speed && s.y >= r.top && s.y <= r.bottom) {
      const before = s.bank.scrollLeft;
      s.bank.scrollLeft += speed;
      if (before !== s.bank.scrollLeft) update(s);
    }
    frame.current = requestAnimationFrame(scroll);
  }
  function reveal(bank: HTMLElement, strip: HTMLElement) {
    const bounds = bank.getBoundingClientRect(),
      rect = strip.getBoundingClientRect();
    if (rect.left < bounds.left + 8)
      bank.scrollLeft += rect.left - bounds.left - 8;
    else if (rect.right > bounds.right - 8)
      bank.scrollLeft += rect.right - bounds.right + 8;
  }
  async function drop(s: Drag) {
    const next = moveGroup(latest.current.groups, s.id, s.index);
    clear();
    if (latest.current.disabled || next === latest.current.groups) {
      announce("Group order unchanged.");
      return;
    }
    if (await latest.current.onReorder(next)) {
      const group = next.find((g) => g.id === s.id)!;
      announce(
        `${group.name} moved to position ${s.index + 1} of ${movable.length}.`,
      );
    } else
      announce(
        "Group order could not be saved. Read the current mix before trying again.",
      );
    requestAnimationFrame(() => {
      if (s.button.isConnected) {
        reveal(s.bank, s.button.closest<HTMLElement>("[data-group-id]")!);
        s.button.focus({ preventScroll: true });
      }
    });
  }
  const remaining = movable.filter((g) => g.id !== drag?.id);
  const marker = drag?.active
    ? remaining[Math.min(drag.index, remaining.length - 1)]?.id
    : undefined;
  return (
    <>
      <span id={instructions} className="sr-only">
        Drag to reorder. Or press Space, use Left and Right arrows, then Space
        to save. Escape cancels.
      </span>
      <span
        className="sr-only"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        {announcement}
      </span>
      {groups.map((group) => (
        <Fragment key={group.id}>
          {children(
            group,
            group.id === "ungrouped" ? undefined : (
              <button
                type="button"
                className="group-order-handle"
                aria-label={`Reorder ${group.name}`}
                aria-describedby={instructions}
                aria-pressed={drag?.active && drag.id === group.id}
                title="Drag to reorder · Space and arrow keys also work"
                disabled={disabled || movable.length < 2}
                data-ordering={
                  drag?.active && drag.id === group.id ? "true" : undefined
                }
                data-drop={
                  marker === group.id
                    ? drag!.index === remaining.length
                      ? "after"
                      : "before"
                    : undefined
                }
                onPointerDown={(e) => {
                  if (
                    disabled ||
                    !e.isPrimary ||
                    e.button !== 0 ||
                    movable.length < 2
                  )
                    return;
                  if (session.current?.mode === "pointer") return;
                  if (session.current?.mode === "keyboard") clear();
                  e.preventDefault();
                  e.stopPropagation();
                  e.currentTarget.focus({ preventScroll: true });
                  const bank =
                    e.currentTarget.closest<HTMLElement>(".desk-bank")!;
                  session.current = {
                    id: group.id,
                    index: movable.findIndex((g) => g.id === group.id),
                    mode: "pointer",
                    pointer: e.pointerId,
                    startX: e.clientX,
                    startY: e.clientY,
                    x: e.clientX,
                    y: e.clientY,
                    active: false,
                    bank,
                    button: e.currentTarget,
                  };
                  e.currentTarget.setPointerCapture(e.pointerId);
                  suppressClick.current = false;
                }}
                onPointerMove={(e) => {
                  const s = session.current;
                  if (!s || s.mode !== "pointer" || s.pointer !== e.pointerId)
                    return;
                  s.x = e.clientX;
                  s.y = e.clientY;
                  if (
                    !s.active &&
                    Math.hypot(s.x - s.startX, s.y - s.startY) >= 6
                  ) {
                    s.active = true;
                    suppressClick.current = true;
                    announce(`${group.name} picked up.`);
                    frame.current = requestAnimationFrame(scroll);
                  }
                  if (s.active) update(s);
                }}
                onPointerUp={(e) => {
                  const s = session.current;
                  if (!s || s.mode !== "pointer" || s.pointer !== e.pointerId)
                    return;
                  const r = s.bank.getBoundingClientRect();
                  if (
                    s.active &&
                    e.clientX >= r.left &&
                    e.clientX <= r.right &&
                    e.clientY >= r.top &&
                    e.clientY <= r.bottom
                  )
                    void drop(s);
                  else clear();
                }}
                onPointerCancel={(e) => {
                  if (session.current?.pointer !== e.pointerId) return;
                  suppressClick.current = true;
                  clear();
                  announce("Group move cancelled.");
                }}
                onLostPointerCapture={() => {
                  if (session.current?.mode === "pointer") clear();
                }}
                onClick={(e) => {
                  if (suppressClick.current && e.detail > 0) {
                    suppressClick.current = false;
                    return;
                  }
                  suppressClick.current = false;
                  const s = session.current;
                  if (s?.mode === "keyboard" && s.id === group.id) {
                    void drop(s);
                    return;
                  }
                  const next: Drag = {
                    id: group.id,
                    index: movable.findIndex((g) => g.id === group.id),
                    mode: "keyboard",
                    pointer: -1,
                    startX: 0,
                    startY: 0,
                    x: 0,
                    y: 0,
                    active: true,
                    bank: e.currentTarget.closest<HTMLElement>(".desk-bank")!,
                    button: e.currentTarget,
                  };
                  session.current = next;
                  setDrag({ ...next });
                  announce(
                    `${group.name} picked up. Use Left and Right arrows, then Space to save. Escape cancels.`,
                  );
                }}
                onKeyDown={(e) => {
                  const s = session.current;
                  if (!s) return;
                  if (e.key === "Escape") {
                    e.preventDefault();
                    suppressClick.current = s.mode === "pointer";
                    clear();
                    announce("Group move cancelled.");
                    return;
                  }
                  if (
                    s.mode !== "keyboard" ||
                    !["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)
                  )
                    return;
                  e.preventDefault();
                  s.index =
                    e.key === "Home"
                      ? 0
                      : e.key === "End"
                        ? movable.length - 1
                        : Math.max(
                            0,
                            Math.min(
                              movable.length - 1,
                              s.index + (e.key === "ArrowRight" ? 1 : -1),
                            ),
                          );
                  setDrag({ ...s });
                  const candidates = Array.from(
                    s.bank.querySelectorAll<HTMLElement>("[data-group-id]"),
                  ).filter(
                    (e) =>
                      e.dataset.groupId !== s.id &&
                      e.dataset.groupId !== "ungrouped",
                  );
                  const target =
                    candidates[Math.min(s.index, candidates.length - 1)];
                  if (target) reveal(s.bank, target);
                  announce(
                    `${group.name}, position ${s.index + 1} of ${movable.length}. Space to save.`,
                  );
                }}
                onBlur={() => {
                  if (session.current?.mode === "keyboard") {
                    clear();
                    announce("Group move cancelled.");
                  }
                }}
              >
                <GripVertical size={18} aria-hidden="true" />
              </button>
            ),
          )}
        </Fragment>
      ))}
      {drag?.active &&
        drag.mode === "pointer" &&
        createPortal(
          <div
            className="group-order-ghost"
            style={{
              left: Math.max(8, Math.min(window.innerWidth - 200, drag.x + 12)),
              top: Math.max(8, drag.y - 46),
            }}
            aria-hidden="true"
          >
            <GripVertical size={18} />
            {groups.find((g) => g.id === drag.id)?.name}
          </div>,
          document.body,
        )}
    </>
  );
}
