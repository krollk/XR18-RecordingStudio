import { useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";

const HOLD_MS = 500;
const MOVE_PX = 10;

function readFavourites(key: string): Set<string> {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return new Set(Array.isArray(saved) ? saved.filter(value => typeof value === "string") : []);
  } catch {
    return new Set();
  }
}

/** Keep scrolling and ordinary row selection distinct from a favourite gesture. */
export function useSongFavourites(key: string) {
  const [ids, setIds] = useState(() => readFavourites(key));
  const latest = useRef(ids);
  const gesture = useRef<{ id: string; pointer: number; x: number; y: number; started: number } | null>(null);
  const suppressClick = useRef(false);

  function toggle(id: string) {
    const next = new Set(latest.current);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    latest.current = next;
    setIds(next);
    try { localStorage.setItem(key, JSON.stringify([...next])); }
    catch { /* Keep the current screen usable if storage is unavailable. */ }
  }

  function rowActions(id: string) {
    function onPointerDown(event: PointerEvent<HTMLElement>) {
      suppressClick.current = false;
      const target = event.target;
      gesture.current = event.isPrimary && event.button === 0 &&
        target instanceof Element && !target.closest("button")
        ? { id, pointer: event.pointerId, x: event.clientX, y: event.clientY, started: event.timeStamp }
        : null;
    }
    function onPointerMove(event: PointerEvent<HTMLElement>) {
      const start = gesture.current;
      if (start?.pointer === event.pointerId &&
          Math.hypot(event.clientX - start.x, event.clientY - start.y) > MOVE_PX) gesture.current = null;
    }
    function onPointerUp(event: PointerEvent<HTMLElement>) {
      const start = gesture.current;
      gesture.current = null;
      if (start?.pointer !== event.pointerId || start.id !== id || event.timeStamp - start.started < HOLD_MS)
        return;
      suppressClick.current = true;
      toggle(id);
    }
    return {
      onPointerDown,
      onPointerMove,
      onPointerUp,
      onPointerCancel: () => { gesture.current = null; },
      onContextMenu: (event: MouseEvent<HTMLElement>) => {
        if (event.target instanceof Element && !event.target.closest("button")) event.preventDefault();
      },
      onClickCapture: (event: MouseEvent<HTMLElement>) => {
        if (!suppressClick.current || event.detail === 0) return;
        suppressClick.current = false;
        event.preventDefault();
        event.stopPropagation();
      },
      onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
        if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
          event.preventDefault();
          if (!event.repeat) toggle(id);
        }
      },
    };
  }

  return {
    ids,
    pinnedOrder: (a: string, b: string) => Number(ids.has(b)) - Number(ids.has(a)),
    rowActions,
  };
}
