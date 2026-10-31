// The group handle represents a member level; stored gains remain relative.
export type GroupMemberLevel = { input: number; db: number; off?: boolean };
export function inputLevel(
  base: number,
  gain: number,
  off: boolean,
  actual?: number,
) {
  const groupOff = gain <= -60;
  return {
    groupOff,
    off: off || groupOff,
    level: off || groupOff ? -90 : (actual ?? base + gain),
  };
}

// Faders edit the effective level, retaining the independent group layer.
export function inputBase(level: number, gain: number, room: boolean) {
  if (gain <= -60) return null;
  const minimum = room ? -89.999 : -60;
  const maximum = room ? 10 : 12;
  return Math.max(minimum, Math.min(level - gain, maximum, maximum - gain));
}
export function groupSummary(
  members: GroupMemberLevel[],
  gain: number,
  actual?: number[],
) {
  const active = members.filter((m) => !m.off);
  const highestBase = active.reduce<GroupMemberLevel | undefined>(
    (best, m) => (!best || m.db > best.db ? m : best),
    undefined,
  );
  const highest = active.reduce<{ input: number; db: number } | undefined>(
    (best, m) => {
      const db = actual ? actual[m.input - 1] : m.db + gain;
      return !best || db > best.db ? { input: m.input, db } : best;
    },
    undefined,
  );
  return {
    allOff: !highestBase,
    off:
      !highestBase || gain <= -60 || (!!actual && (highest?.db ?? -90) <= -90),
    basePeak: highestBase?.db ?? 0,
    level: highest?.db ?? 0,
    highestInput: gain <= -60 ? highestBase?.input : highest?.input,
  };
}

export function clampGroupGain(
  requested: number,
  members: GroupMemberLevel[],
  room: boolean,
) {
  if (requested <= -60) return -60;
  const active = members.filter((m) => !m.off).map((m) => m.db);
  if (!active.length) return 0;
  const lower = room
    ? Math.max(-59.999, -89.999 - Math.min(...active))
    : -59.999;
  // Gain is relative to the retained bases; only the effective level has a ceiling.
  const upper = (room ? 10 : 12) - Math.max(...active);
  return Math.max(lower, Math.min(requested, upper));
}

export function absoluteGroupGain(
  level: number,
  members: GroupMemberLevel[],
  room: boolean,
) {
  const active = members.filter((m) => !m.off);
  if (!active.length) return null;
  // Only an explicit Off action silences the group. Low finite requests clamp.
  return clampGroupGain(
    Math.max(-59.999, level - Math.max(...active.map((m) => m.db))),
    members,
    room,
  );
}

export function groupLayers(
  gains: Record<string, number> = {},
  remembered: Record<string, number> = {},
  id: string,
  gain: number,
) {
  const previous = gains[id] ?? 0;
  return {
    gains: { ...gains, [id]: gain },
    restore_gains: {
      ...remembered,
      ...(gain > -60
        ? { [id]: gain }
        : previous > -60
          ? { [id]: previous }
          : {}),
    },
  };
}
