import { Pause, Play, SkipBack, SkipForward, Square, type LucideIcon } from "lucide-react";

type Action = () => void;

export function TransportIconButton({ icon: Icon, label, action, keepFocus = false, primary = false }: {
  icon: LucideIcon; label: string; action?: Action; keepFocus?: boolean; primary?: boolean;
}) {
  return <button type="button" className={primary ? "transport-icon primary" : "transport-icon"}
    aria-label={label} title={label} disabled={!action && !keepFocus}
    aria-disabled={keepFocus ? !action : undefined} onClick={action}>
    <Icon size={20} aria-hidden="true" />
  </button>;
}

export function PlaybackButtons({ previous, playPause, stop, next, playing = false, playLabel,
  stopLabel = "Stop", showPlay = true, keepFocus = false, primaryPlay = false }: {
  previous?: Action; playPause?: Action; stop?: Action; next?: Action; playing?: boolean;
  playLabel?: string; stopLabel?: string; showPlay?: boolean; keepFocus?: boolean; primaryPlay?: boolean;
}) {
  return <div className="playback-buttons" role="group" aria-label="Playback">
    <TransportIconButton icon={SkipBack} label="Previous section" action={previous} />
    {showPlay && <TransportIconButton icon={playing ? Pause : Play} label={playLabel ?? (playing ? "Pause" : "Play")}
      action={playPause} keepFocus={keepFocus} primary={primaryPlay} />}
    <TransportIconButton icon={Square} label={stopLabel} action={stop} keepFocus={keepFocus} />
    <TransportIconButton icon={SkipForward} label="Next section" action={next} />
  </div>;
}
