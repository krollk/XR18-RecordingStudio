import { useSyncExternalStore } from "react";
import { Meter } from "./DeskControls";
import type { RoomMeterFeed } from "./room-meters";

export function RoomMeter({
  feed,
  inputs,
  identity,
  epoch,
  name,
}: {
  feed: RoomMeterFeed;
  inputs: readonly number[];
  identity: string;
  epoch: number;
  name: string;
}) {
  const level = useSyncExternalStore(feed.subscribe, () =>
    feed.level(inputs, identity, epoch),
  );
  return <Meter level={level} label={`${name} meter`} />;
}
