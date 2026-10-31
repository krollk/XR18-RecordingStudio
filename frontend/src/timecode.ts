export function formatTime(value: number): string {
  const ms = Math.max(0, Math.round(value * 1000));
  return `${Math.floor(ms / 3600000)
    .toString()
    .padStart(2, "0")}:${Math.floor((ms / 60000) % 60)
    .toString()
    .padStart(2, "0")}:${Math.floor((ms / 1000) % 60)
    .toString()
    .padStart(2, "0")}.${(ms % 1000).toString().padStart(3, "0")}`;
}
export function parseTime(text: string): number | null {
  if (!/^\d+(?::[0-5]?\d){0,2}(?:\.\d{1,3})?$/.test(text.trim())) return null;
  const n = text
    .trim()
    .split(":")
    .reduce((a, b) => a * 60 + Number(b), 0);
  return Number.isFinite(n) ? n : null;
}
export function sectionIndex(
  markers: { seconds: number; end_seconds?: number }[],
  start: number,
  end: number,
): number {
  return markers.findIndex(
    (m) =>
      Math.abs(m.seconds - start) < 0.002 &&
      m.end_seconds !== undefined &&
      Math.abs(m.end_seconds - end) < 0.002,
  );
}
