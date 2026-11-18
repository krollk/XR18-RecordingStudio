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
  return { reference_source: value.reference_source === "stems" ? "stems" : "master", stems };
}
