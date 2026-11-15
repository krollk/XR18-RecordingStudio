import { useEffect, useRef, useState } from "react";
import { integration, type Connection } from "./openai-client";
import { useResearchPreferences } from "./research-preferences";

export function ResearchSettings({
  connection,
}: {
  connection: Connection | null;
}) {
  const { options, preferences, update, error, storageError } =
    useResearchPreferences();
  const [testing, setTesting] = useState(false);
  const [message, setMessage] = useState("");
  const [testError, setTestError] = useState("");
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  const selected = options?.models.find(
    (item) => item.id === preferences?.model,
  );
  return (
    <section
      className="ai-research-settings"
      aria-label="Song research preferences"
    >
      <h3>Song research settings</h3>
      <p className="hint">
        Changes are saved automatically in this browser and used by Songs
        research.
      </p>
      {error && <p role="alert">{error}</p>}
      {!options || !preferences || !selected ? (
        <p role="status">Loading research settings…</p>
      ) : (
        <>
          <div className="ai-research-selectors">
            <label>
              Research model
              <select
                value={preferences.model}
                disabled={testing}
                onChange={(event) => {
                  const next = options.models.find(
                    (item) => item.id === event.target.value,
                  )!;
                  const effort = next.efforts.includes(preferences.effort)
                    ? preferences.effort
                    : options.default_effort;
                  update({ ...preferences, model: next.id, effort });
                  setMessage(
                    effort !== preferences.effort
                      ? "Light reasoning selected because this model does not support the previous effort."
                      : "",
                  );
                  setTestError("");
                }}
              >
                {options.models.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Reasoning effort
              <select
                value={preferences.effort}
                disabled={testing}
                onChange={(event) =>
                  update({ ...preferences, effort: event.target.value })
                }
              >
                {selected.efforts.map((effort) => (
                  <option key={effort} value={effort}>
                    {options.effort_labels[effort]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Reasoning mode
              <select
                value={preferences.mode}
                disabled={testing}
                onChange={(event) =>
                  update({ ...preferences, mode: event.target.value })
                }
              >
                {selected.modes.map((mode) => (
                  <option key={mode} value={mode}>
                    {mode === "pro" ? "Pro" : "Standard"}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="hint">
            Higher effort and Pro mode can take longer and use more API credit.
            Requests are limited to three minutes and 24,000 output/reasoning
            tokens. Ultra is a separate multi-agent workflow, not an API effort
            setting.
          </p>
          <button
            type="button"
            disabled={testing || !connection?.unlocked}
            onClick={async () => {
              setTesting(true);
              setMessage("");
              setTestError("");
              try {
                const result = await integration<{ message: string }>("test", {
                  model: preferences.model,
                });
                if (active.current) setMessage(result.message);
              } catch (failure) {
                if (active.current)
                  setTestError(
                    failure instanceof Error
                      ? failure.message
                      : "Model test failed.",
                  );
              } finally {
                if (active.current) setTesting(false);
              }
            }}
          >
            {testing ? "Testing model…" : "Test selected model"}
          </button>
          {!connection?.unlocked && (
            <p className="hint">
              Unlock the saved key above to test model access or research songs.
            </p>
          )}
          {message && <p role="status">{message}</p>}
          {testError && (
            <p className="error-text" role="alert">
              {testError}
            </p>
          )}
          <label>
            Research prompt
            <textarea
              rows={14}
              value={preferences.prompt}
              maxLength={options.max_prompt_length}
              aria-describedby="research-prompt-help"
              onChange={(event) =>
                update({ ...preferences, prompt: event.target.value })
              }
            />
          </label>
          <div className="ai-prompt-tools">
            <span className="hint">
              {preferences.prompt.length.toLocaleString()} /{" "}
              {options.max_prompt_length.toLocaleString()} characters
            </span>
            <button
              type="button"
              disabled={preferences.prompt === options.default_prompt}
              onClick={() =>
                update({ ...preferences, prompt: options.default_prompt })
              }
            >
              Reset prompt
            </button>
          </div>
          {!preferences.prompt.trim() && (
            <p role="alert">Enter a prompt before researching a song.</p>
          )}
          <p id="research-prompt-help" className="hint">
            Title, artist and recording version are appended automatically. The
            required song-map format and checks for unverified timings still
            apply.
          </p>
        </>
      )}
      {storageError && <p role="alert">{storageError}</p>}
    </section>
  );
}
