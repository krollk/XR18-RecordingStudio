export const MAX_WAVEFORM_ZOOM = 128;

export function waveformStart(left: number, min: number, max: number, span: number, follow?: number) {
  const desired = follow === undefined ? left : follow - span / 2;
  return Math.max(min, Math.min(max - span, desired));
}
