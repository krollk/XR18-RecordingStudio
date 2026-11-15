import { useEffect, useState } from "react";
import { integration } from "./openai-client";

export type ResearchOptions = {
  models: { id: string; label: string; efforts: string[]; modes: string[] }[];
  effort_labels: Record<string, string>;
  default_model: string;
  default_effort: string;
  default_mode: string;
  default_prompt: string;
  max_prompt_length: number;
};
export type ResearchPreferences = {
  model: string;
  effort: string;
  mode: string;
  prompt: string;
};
const storageKey = "xr18-song-research-v1";
const changed = "xr18-research-preferences-changed";

export function readResearchPreferences(
  options: ResearchOptions,
): ResearchPreferences {
  let saved: Partial<ResearchPreferences> | null = null;
  try {
    saved = JSON.parse(localStorage.getItem(storageKey) || "null");
  } catch {
    /* Fall back to defaults. */
  }
  const model =
    options.models.find((item) => item.id === saved?.model) ||
    options.models.find((item) => item.id === options.default_model)!;
  return {
    model: model.id,
    effort: model.efforts.includes(saved?.effort || "")
      ? saved!.effort!
      : options.default_effort,
    mode: model.modes.includes(saved?.mode || "")
      ? saved!.mode!
      : options.default_mode,
    prompt:
      typeof saved?.prompt === "string" &&
      saved.prompt.length <= options.max_prompt_length
        ? saved.prompt
        : options.default_prompt,
  };
}

export function useResearchPreferences() {
  const [options, setOptions] = useState<ResearchOptions | null>(null);
  const [preferences, setPreferences] = useState<ResearchPreferences | null>(
    null,
  );
  const [error, setError] = useState("");
  const [storageError, setStorageError] = useState("");
  useEffect(() => {
    let active = true;
    integration<ResearchOptions>("options")
      .then((value) => {
        if (!active) return;
        setOptions(value);
        setPreferences(readResearchPreferences(value));
      })
      .catch((failure) => {
        if (active)
          setError(
            failure instanceof Error
              ? failure.message
              : "Could not read research settings.",
          );
      });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (!options) return;
    const refresh = () => setPreferences(readResearchPreferences(options));
    const storage = (event: StorageEvent) => {
      if (event.key === storageKey || event.key === null) refresh();
    };
    window.addEventListener("storage", storage);
    window.addEventListener(changed, refresh);
    window.addEventListener("focus", refresh);
    return () => {
      window.removeEventListener("storage", storage);
      window.removeEventListener(changed, refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [options]);
  function update(value: ResearchPreferences) {
    setPreferences(value);
    try {
      localStorage.setItem(storageKey, JSON.stringify(value));
      setStorageError("");
      window.dispatchEvent(new Event(changed));
    } catch {
      setStorageError(
        "This browser could not save your changes. Research will use the last saved settings.",
      );
    }
  }
  return { options, preferences, update, error, storageError };
}
