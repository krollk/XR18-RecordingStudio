import { useSyncExternalStore } from "react";
import { Meter } from "./DeskControls";
import type { RoomMeterFeed } from "./room-meters";

const meterInputs = Array.from({ length: 17 }, (_, index) => [index + 1]);

export function InputMeterBridge({ feed, identity, epoch }: {
  feed: RoomMeterFeed;
  identity: string;
  epoch: number;
}) {
  return <section className="input-bridge" aria-label="Console input meters">
    <div><h2>Input monitor</h2><small>Peak · dBFS</small></div>
    <div className="input-bridge-bank">
      {meterInputs.map(inputs => {
        const number = inputs[0];
        const label = number === 17 ? "17/18" : String(number).padStart(2, "0");
        return <div key={number}>
          <RoomMeter feed={feed} identity={identity} epoch={epoch} inputs={inputs} name={`Input ${label}`} />
          <small aria-hidden="true">{label}</small>
        </div>;
      })}
    </div>
  </section>;
}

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
