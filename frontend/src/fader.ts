// More travel around normal mixing levels, matching the console's fader feel.
export function faderPosition(db: number, min: number, max: number): number {
  const points = [
    [min, 0],
    [-30, 0.25],
    [-10, 0.5],
    [0, 0.75],
    [max, 1],
  ];
  for (let i = 1; i < points.length; i++)
    if (db <= points[i][0]) {
      const [a, x] = points[i - 1],
        [b, y] = points[i];
      return Math.max(0, Math.min(1, x + ((db - a) / (b - a)) * (y - x)));
    }
  return 1;
}
export function faderDb(position: number, min: number, max: number): number {
  const points = [
    [min, 0],
    [-30, 0.25],
    [-10, 0.5],
    [0, 0.75],
    [max, 1],
  ];
  for (let i = 1; i < points.length; i++)
    if (position <= points[i][1]) {
      const [a, x] = points[i - 1],
        [b, y] = points[i];
      return (
        Math.round(
          Math.max(
            min,
            Math.min(max, a + ((position - x) / (y - x)) * (b - a)),
          ) * 10,
        ) / 10
      );
    }
  return max;
}

// Mix groups can reach below an input's -60 dB minimum. Reserve the small
// interval above Off for that extension, keeping every shared dB mark aligned.
export function deskPosition(
  db: number,
  min: number,
  max: number,
  detent: boolean,
): number {
  if (!detent) return faderPosition(db, min, max);
  if (min < -60 && db < -60)
    return 0.005 + 0.02 * Math.max(0, (db - min) / (-60 - min));
  return 0.025 + 0.975 * faderPosition(db, Math.max(-60, min), max);
}

export function deskDb(
  position: number,
  min: number,
  max: number,
  detent: boolean,
): number {
  if (!detent) return faderDb(position, min, max);
  if (min < -60 && position < 0.025)
    return (
      Math.round(
        Math.max(min, min + ((position - 0.005) / 0.02) * (-60 - min)) * 10,
      ) / 10
    );
  return faderDb(
    Math.max(0, (position - 0.025) / 0.975),
    Math.max(-60, min),
    max,
  );
}
