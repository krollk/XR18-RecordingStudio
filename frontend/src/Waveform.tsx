import { memo, useMemo } from "react";
import type { Peaks, Take } from "./types";
import { time } from "./api";
import { markerTime } from "./Markers";
export const Waveform = memo(function Waveform({
  peaks,
  take,
  position,
  onSeek,
}: {
  peaks: Peaks;
  take: Take;
  position: number;
  onSeek: (n: number) => void;
}) {
  const duration = take.frames / take.sample_rate;
  const paths = useMemo(
    () =>
      peaks.channels.map((c) => ({
        input: c.input,
        d: c.peaks
          .map(
            (p, i) =>
              `M${((i * 1000) / c.peaks.length).toFixed(1)},${(24 - p * 23).toFixed(1)}v${(p * 46).toFixed(1)}`,
          )
          .join(" "),
      })),
    [peaks],
  );
  return (
    <div className="wave-tracks">
      <div className="wave-ruler">
        <span>INPUT / USB RETURN</span>
        <span>
          {time(0)} — {time(duration)}
        </span>
      </div>
      {take.annotations.markers.length > 0 && (
        <div className="marker-rail">
          <svg
            viewBox="0 0 1000 28"
            preserveAspectRatio="none"
            role="img"
            aria-label="Saved marker sections"
          >
            {take.annotations.markers.map((marker, i) => (
              <g key={i}>
                <title>
                  {marker.name}: {markerTime(marker.seconds)}
                  {marker.end_seconds !== undefined
                    ? ` to ${markerTime(marker.end_seconds)}`
                    : ""}
                </title>
                {marker.end_seconds !== undefined && (
                  <rect
                    className="marker-region"
                    x={(marker.seconds / duration) * 1000}
                    width={
                      ((marker.end_seconds - marker.seconds) / duration) * 1000
                    }
                    y="0"
                    height="28"
                  />
                )}
                <line
                  className="marker-boundary"
                  x1={(marker.seconds / duration) * 1000}
                  x2={(marker.seconds / duration) * 1000}
                  y1="0"
                  y2="28"
                />
                <text x={(marker.seconds / duration) * 1000 + 4} y="18">
                  {marker.name.slice(0, 24)}
                </text>
              </g>
            ))}
          </svg>
        </div>
      )}
      {paths.map((c) => (
        <div className="wave-row" key={c.input}>
          <span>
            <b>{String(c.input).padStart(2, "0")}</b>
            {take.channels.find((t) => t.input === c.input)?.name}
            <small>USB {c.input} · unity gain</small>
          </span>
          <svg
            viewBox="0 0 1000 48"
            preserveAspectRatio="none"
            role="img"
            aria-label={`Waveform input ${c.input}`}
            onClick={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              onSeek(((e.clientX - box.left) / box.width) * duration);
            }}
          >
            {take.annotations.markers.map((marker, i) => (
              <g key={i} className="wave-marker">
                <title>{marker.name}</title>
                {marker.end_seconds !== undefined && (
                  <rect
                    className="marker-region"
                    x={(marker.seconds / duration) * 1000}
                    width={
                      ((marker.end_seconds - marker.seconds) / duration) * 1000
                    }
                    y="0"
                    height="48"
                  />
                )}
                <line
                  className="marker-boundary"
                  x1={(marker.seconds / duration) * 1000}
                  x2={(marker.seconds / duration) * 1000}
                  y1="0"
                  y2="48"
                />
                {marker.end_seconds !== undefined && (
                  <line
                    className="marker-boundary"
                    x1={(marker.end_seconds / duration) * 1000}
                    x2={(marker.end_seconds / duration) * 1000}
                    y1="0"
                    y2="48"
                  />
                )}
              </g>
            ))}
            <path d={c.d} />
            <line
              x1={(position / duration) * 1000}
              x2={(position / duration) * 1000}
              y1="0"
              y2="48"
              className="playhead"
            />
          </svg>
        </div>
      ))}
    </div>
  );
});
