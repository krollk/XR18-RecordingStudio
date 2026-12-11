import { useEffect, useState } from "react";
import { request, type Binding, type LiveChart, type Manifest } from "./showtime-client";

export function previewForMode(chart: LiveChart | null, mode: "band" | "reference" | undefined, mapRevision?: string | null) {
  if (chart && mode === "band" && mapRevision == null && (chart.reference || chart.map_revision)) {
    return { ...chart, map_revision: null, reference: undefined };
  }
  return chart;
}

export function playablePreview(chart: LiveChart | null, mode: "band" | "reference") {
  const sections = chart?.song.arrangement?.sections;
  if (!Array.isArray(sections) || !sections.length) return false;
  if (mode === "band") return true;
  const reference = chart?.reference;
  return reference?.asset === "retained" && Array.isArray(reference.anchors) && reference.anchors.some(anchor =>
    anchor && Number.isFinite(anchor.seconds) && anchor.bar >= 1 && anchor.beat >= 1 &&
    sections.some(section => section && section.id === anchor.section_id));
}

async function fetchPreview(binding: Binding, songId: string, legacy: boolean, signal: AbortSignal): Promise<LiveChart> {
  const id = encodeURIComponent(songId);
  if (!legacy) return request<LiveChart>("catalog/" + id + "/chart", binding, { signal });
  // Older Pis expose the saved chart in the manifest. No practice audio is needed here.
  const pack = await request<Manifest>("pack/" + id, binding, { signal });
  const reference = pack.reference;
  return { song: pack.song, revision: pack.revision,
    reference: reference && pack.assets?.[reference.asset] ? {
      asset: "retained", timing: "unverified", message: "", anchors: reference.anchors, review: reference.review,
    } : undefined };
}

export function useShowtimePreview(binding: Binding | null, songId: string | undefined, legacy: boolean, instance: string | undefined) {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<{ binding: Binding; songId: string; instance: string; legacy: boolean;
    attempt: number; chart: LiveChart | null; error: string }>();
  useEffect(() => {
    if (!binding || !instance || !songId) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]);
    const target = { binding, songId, instance, legacy, attempt };
    void fetchPreview(binding, songId, legacy, signal).then(chart => {
      if (chart.song?.id !== songId) throw new Error("Studio returned a different song.");
      if (!controller.signal.aborted) setLoaded({ ...target, chart, error: "" });
    }).catch(problem => {
      if (!controller.signal.aborted) setLoaded({ ...target, chart: null,
        error: problem instanceof Error ? problem.message : "Could not load the chart." });
    });
    return () => controller.abort();
  }, [binding, songId, instance, legacy, attempt]);
  const current = loaded?.binding === binding && loaded?.songId === songId && loaded?.instance === instance &&
    loaded?.legacy === legacy && loaded?.attempt === attempt ? loaded : undefined;
  return { chart: current?.chart ?? null, error: current?.error ?? "", retry: () => setAttempt(value => value + 1) };
}
