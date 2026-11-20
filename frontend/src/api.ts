export class ApiError extends Error {
  constructor(
    message: string,
    public code?: string,
    public status?: number,
  ) {
    super(message);
  }
}
export async function api<T>(path: string, payload?: unknown): Promise<T> {
  const controller = new AbortController();
  const songAction = path === "songs" && !!payload && typeof payload === "object" && "action" in payload ? payload.action : undefined;
  const referencePreparation = songAction === "reference-start" || songAction === "reference-prepare" || songAction === "reference-timeline-start";
  const timer = setTimeout(
    () => controller.abort(),
    songAction === "reference-stems-status" ? 10000 :
    referencePreparation || path === "recover-take" || path === "edit-take-audio" ? 600000 : path === "waveform" ? 120000 : path === "songs" ? 200000 : 30000,
  );
  try {
    const response = await fetch(
      "/api/" + path,
      payload === undefined
        ? { signal: controller.signal }
        : {
            signal: controller.signal,
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Studio-Client": "1",
            },
            body: JSON.stringify(payload),
          },
    );
    const result = await response.json();
    if (!response.ok)
      throw new ApiError(result.error || "Request failed", result.code, response.status);
    return result;
  } catch (error) {
    if (controller.signal.aborted) {
      if (songAction === "reference-stems-status")
        throw new Error("Studio did not reply with split progress. Checking again…");
      throw new Error(
        "The recorder did not reply in time. Check its current state before retrying.",
      );
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
export const enc = encodeURIComponent;
export const time = (seconds = 0) => {
  const n = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  return `${Math.floor(n / 3600)
    .toString()
    .padStart(
      2,
      "0",
    )}:${Math.floor(n / 60) % 60 < 10 ? "0" : ""}${Math.floor(n / 60) % 60}:${(n % 60).toString().padStart(2, "0")}`;
};
export const file = (session: string, take: string, name: string) =>
  `/api/files/${enc(session)}/${enc(take)}/${enc(name)}`;
