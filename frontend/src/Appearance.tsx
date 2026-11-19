import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";

const storageKey = "xr18-appearance";
type Appearance = "afterhours" | "daylight";
const listeners = new Set<() => void>();

function readPreference(): Appearance {
  try {
    return localStorage.getItem(storageKey) === "daylight" ? "daylight" : "afterhours";
  } catch {
    return "afterhours";
  }
}

function applyAppearance(value: Appearance) {
  document.documentElement.dataset.appearance = value;
  document.querySelector('meta[name="theme-color"]')?.setAttribute(
    "content", value === "daylight" ? "#e9e8e0" : "#0b101d",
  );
  listeners.forEach(listener => listener());
}

export function initializeAppearance() {
  applyAppearance(readPreference());
  window.addEventListener("storage", event => {
    if (event.key === storageKey || event.key === null) applyAppearance(readPreference());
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
  try { localStorage.setItem(storageKey, value); } catch { /* Current page still uses the choice. */ }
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
