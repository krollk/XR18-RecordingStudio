import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";

const appearanceKey = "xr18-appearance";
const layoutKey = "xr18-studio-layout";
type Appearance = "afterhours" | "daylight";
type StudioLayout = "auto" | "desktop";
const listeners = new Set<() => void>();

function readPreference(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function savePreference(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* Current page still uses the choice. */ }
}

function applyAppearance(value: Appearance) {
  document.documentElement.dataset.appearance = value;
  document.querySelector('meta[name="theme-color"]')?.setAttribute(
    "content", value === "daylight" ? "#e9e8e0" : "#0b101d",
  );
  listeners.forEach(listener => listener());
}

export function initializeAppearance() {
  const restore = () => applyAppearance(readPreference(appearanceKey) === "daylight" ? "daylight" : "afterhours");
  restore();
  window.addEventListener("storage", event => {
    if (event.key === appearanceKey || event.key === null) restore();
  });
}

function applyLayout(value: StudioLayout) {
  document.documentElement.dataset.studioLayout = value;
  listeners.forEach(listener => listener());
}

export function initializeStudioLayout() {
  const restore = () => applyLayout(readPreference(layoutKey) === "desktop" ? "desktop" : "auto");
  restore();
  window.addEventListener("storage", event => {
    if (event.key === layoutKey || event.key === null) restore();
  });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

function useAppearance() {
  return useSyncExternalStore(subscribe, () => document.documentElement.dataset.appearance || "afterhours");
}

function chooseAppearance(value: Appearance) {
  applyAppearance(value);
  savePreference(appearanceKey, value);
}

export function AppearanceSwitch() {
  const daylight = useAppearance() === "daylight";
  const target = daylight ? "Afterhours" : "Daylight Console";
  return <button type="button" className="appearance-switch"
    aria-label={`Switch to ${target}`} title={`Switch to ${target}`}
    onClick={() => chooseAppearance(daylight ? "afterhours" : "daylight")}>
    {daylight ? <Sun size={17} /> : <Moon size={17} />}
    {daylight ? "Daylight Console" : "Afterhours"}
  </button>;
}

export function AppearanceSelect() {
  const current = useAppearance();
  return <label className="appearance-choice">
    Appearance
    <select value={current} onChange={event => {
      chooseAppearance(event.target.value === "daylight" ? "daylight" : "afterhours");
    }}>
      <option value="afterhours">Afterhours</option>
      <option value="daylight">Daylight Console</option>
    </select>
  </label>;
}

export function StudioLayoutSelect() {
  const current = useSyncExternalStore(subscribe, () => document.documentElement.dataset.studioLayout || "auto");
  return <label className="appearance-choice">
    Layout
    <select value={current} onChange={event => {
      const value = event.target.value === "desktop" ? "desktop" : "auto";
      applyLayout(value);
      savePreference(layoutKey, value);
    }}>
      <option value="auto">Automatic</option>
      <option value="desktop">Desktop</option>
    </select>
  </label>;
}
