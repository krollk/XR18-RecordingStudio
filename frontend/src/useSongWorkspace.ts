import { useEffect, useLayoutEffect, useRef, useState } from "react";

export function useSongWorkspace(inWorkspace: boolean, followingRun?: string, sectionId?: string) {
  const workspace = useRef<HTMLElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);
  const sections = useRef<HTMLElement>(null);
  const [pausedRun, setPausedRun] = useState<string>();
  const following = Boolean(followingRun && pausedRun !== followingRun);

  function reveal(element: HTMLElement) {
    const box = element.getBoundingClientRect();
    const top = (document.querySelector(".topbar")?.getBoundingClientRect().bottom ?? 0) +
      (toolbar.current?.offsetHeight ?? 0) + 8;
    const bottom = (document.querySelector(".transport")?.getBoundingClientRect().top ?? window.innerHeight) - 8;
    const delta = box.top < top ? box.top - top :
      box.bottom > bottom ? Math.min(box.bottom - bottom, box.top - top) : 0;
    if (delta) window.scrollBy({ top: delta, behavior: "instant" });
  }

  function pauseFollowing() {
    if (followingRun) setPausedRun(followingRun);
  }

  function jumpToSection() {
    const current = sections.current?.querySelector<HTMLElement>("summary[aria-current]");
    if (!current) return;
    setPausedRun(undefined);
    reveal(current);
  }

  useLayoutEffect(() => {
    const area = workspace.current;
    const controls = toolbar.current;
    if (!inWorkspace || !area || !controls) return;
    const keepVisible = (target: EventTarget | null) => {
      if (target instanceof HTMLElement && !target.closest("dialog") &&
          area.contains(target) && !controls.contains(target))
        reveal(target);
    };
    const onFocus = (event: FocusEvent) => keepVisible(event.target);
    const navigation = document.querySelector(".topbar");
    const observer = new ResizeObserver(() => {
      area.style.setProperty("--song-toolbar-height", `${controls.offsetHeight}px`);
      area.style.setProperty("--song-navigation-height", `${navigation?.getBoundingClientRect().height ?? 0}px`);
      keepVisible(document.activeElement);
    });
    observer.observe(controls);
    if (navigation) observer.observe(navigation);
    area.addEventListener("focusin", onFocus);
    return () => {
      observer.disconnect();
      area.removeEventListener("focusin", onFocus);
    };
  }, [inWorkspace]);

  useEffect(() => {
    if (!followingRun) return;
    const onBrowse = () => setPausedRun(followingRun);
    const onKey = (event: KeyboardEvent) => {
      if (!(event.target instanceof HTMLElement) ||
        event.target.closest("input, select, textarea, [contenteditable]") ||
        (event.key === " " && event.target.closest("button, summary"))) return;
      if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "].includes(event.key))
        onBrowse();
    };
    const onScrollbar = (event: PointerEvent) => {
      if (event.clientX >= document.documentElement.clientWidth) onBrowse();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onScrollbar, { passive: true });
    window.addEventListener("wheel", onBrowse, { passive: true });
    window.addEventListener("touchmove", onBrowse, { passive: true });
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onScrollbar);
      window.removeEventListener("wheel", onBrowse);
      window.removeEventListener("touchmove", onBrowse);
    };
  }, [followingRun]);

  useLayoutEffect(() => {
    if (!following || !sectionId) return;
    const focused = document.activeElement;
    if (focused && sections.current?.contains(focused)) return;
    const current = sections.current?.querySelector<HTMLElement>("summary[aria-current]");
    if (current) reveal(current);
  }, [following, sectionId, followingRun]);

  return { workspace, toolbar, sections, jumpToSection, pauseFollowing };
}
