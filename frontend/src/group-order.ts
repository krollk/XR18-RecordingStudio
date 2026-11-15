import type { RoomGroup } from "./types";

/** Move a named group; the synthetic Ungrouped strip always follows it. */
export function moveGroup(groups: RoomGroup[], id: string, index: number) {
  const movable = groups.filter((g) => g.id !== "ungrouped");
  const source = movable.find((g) => g.id === id);
  if (!source) return groups;
  const next = movable.filter((g) => g.id !== id);
  next.splice(Math.max(0, Math.min(next.length, index)), 0, source);
  next.push(...groups.filter((g) => g.id === "ungrouped"));
  return next.every((g, i) => g === groups[i]) ? groups : next;
}

export function groupDropIndex(centres: number[], x: number) {
  const index = centres.findIndex((centre) => x < centre);
  return index < 0 ? centres.length : index;
}

/** Editing membership/name must retain a group's chosen position. */
export function replaceGroup(groups: RoomGroup[], group: RoomGroup) {
  const next = groups
    .map((g) =>
      g.id === group.id
        ? group
        : {
            ...g,
            members: g.members.filter((i) => !group.members.includes(i)),
          },
    )
    .filter((g) => g.members.length);
  return groups.some((g) => g.id === group.id) ? next : [...next, group];
}
