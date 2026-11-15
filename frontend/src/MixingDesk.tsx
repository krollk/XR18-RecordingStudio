import { useLayoutEffect, useRef, type ReactNode } from "react";

/** Measure layout space only; audio controls and their scales stay in Strip. */
export function MixingDesk({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const viewport = ref.current!;
    const desk = viewport.querySelector<HTMLElement>(".mixing-desk")!;
    let frame = 0;
    let previousSpace = -1;
    let previousTools = -1;
    const measure = () => {
      const top = viewport.getBoundingClientRect().top + window.scrollY;
      const bottom =
        document.querySelector(".transport")?.getBoundingClientRect().height ??
        88;
      const available = Math.max(
        0,
        Math.floor(window.innerHeight - top - bottom - 16),
      );
      // Read natural content, rather than the shared row that this measurement
      // sizes. Linked inputs, loading states and errors can have different heights.
      const tools = Math.ceil(
        Math.max(
          0,
          ...Array.from(
            desk.querySelectorAll<HTMLElement>(".strip-inline-content"),
            (element) => element.getBoundingClientRect().height,
          ),
        ),
      );
      if (available !== previousSpace) {
        viewport.style.setProperty("--desk-space", `${available}px`);
        viewport.toggleAttribute("data-contained", available >= 480);
        previousSpace = available;
      }
      if (tools !== previousTools) {
        desk.style.setProperty("--desk-tools-height", `${tools}px`);
        previousTools = tools;
      }
    };
    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    };
    const observer = new ResizeObserver(schedule);
    const observed = new Set<Element>();
    const observeLayout = () => {
      const wanted = new Set<Element>(
        [
          viewport.closest("main"),
          document.querySelector(".topbar"),
          document.querySelector(".transport"),
          ...desk.querySelectorAll(".strip-inline-content"),
        ].filter((element): element is Element => element !== null),
      );
      for (const element of observed) {
        if (!wanted.has(element)) {
          observer.unobserve(element);
          observed.delete(element);
        }
      }
      for (const element of wanted) {
        if (!observed.has(element)) {
          observer.observe(element);
          observed.add(element);
        }
      }
    };
    const children = new MutationObserver(() => {
      observeLayout();
      schedule();
    });
    children.observe(desk, { childList: true, subtree: true });
    observeLayout();
    window.addEventListener("resize", schedule);
    measure();
    return () => {
      observer.disconnect();
      children.disconnect();
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(frame);
    };
  }, []);
  return (
    <div
      className="desk-viewport"
      ref={ref}
      tabIndex={0}
      role="region"
      aria-label="Mixer controls, scroll vertically for more"
    >
      <div className={`mixing-desk ${className}`}>{children}</div>
    </div>
  );
}
