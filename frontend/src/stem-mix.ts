export const stemNames = ["vocals", "guitar", "bass", "drums", "other"] as const;
export type StemName = typeof stemNames[number];
export function stemLabel(name: StemName) {
  return name === "guitar" ? "Guitars" : name[0].toUpperCase() + name.slice(1);
}
export type StemLevels = Record<StemName, { enabled: boolean; volume: number }>;
export type StemMix = { reference_source?: "master" | "stems"; stems?: StemLevels };
export const defaultStemLevels = (): StemLevels => Object.fromEntries(stemNames.map(name =>
  [name, { enabled: true, volume: 1 }])) as StemLevels;
export function cleanStemMix(value: StemMix = {}): Required<StemMix> {
  const stems = defaultStemLevels();
  for (const name of stemNames) {
    const entry = value.stems?.[name];
    if (entry && typeof entry.enabled === "boolean" && Number.isFinite(entry.volume))
      stems[name] = { enabled: entry.enabled, volume: Math.max(0, Math.min(1, entry.volume)) };
  }
  if (!stemNames.some(name => stems[name].enabled)) stems.vocals.enabled = true;
  const fullMix = stemNames.every(name => stems[name].enabled && stems[name].volume === 1);
  return { reference_source: fullMix ? "master" : "stems", stems };
}

export function restoreStemMix(value?: StemMix | null): Required<StemMix> {
  // Older master preferences may carry an inaudible stem selection from a
  // previous mix. Keep the full mix the listener actually selected.
  return cleanStemMix(value?.reference_source === "master" ? undefined : value ?? undefined);
}

export function changeStem(mix: Required<StemMix>, name: StemName, patch: Partial<StemLevels[StemName]>) {
  return cleanStemMix({ stems: { ...mix.stems, [name]: { ...mix.stems[name], ...patch } } });
}
