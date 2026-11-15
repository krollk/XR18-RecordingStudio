import { useEffect, useRef, useState } from "react";
import { LockKeyhole } from "lucide-react";
import "./openai-settings.css";
import { NavLink } from "react-router-dom";

import { integration, type Connection } from "./openai-client";
import { CloudConnections } from "./CloudConnections";

export function OpenAISettings() {
  const [connection, setConnection] = useState<Connection | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [billing, setBilling] = useState(false);
  const [replace, setReplace] = useState(false);
  const [remove, setRemove] = useState(false);
  const keyInput = useRef<HTMLInputElement>(null);
  const phraseInput = useRef<HTMLInputElement>(null);
  const confirmationInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    const refresh = () =>
      integration<Connection>("status")
        .then((value) => {
          if (active) {
            setConnection(value);
          }
        })
        .catch(() => {
          if (active)
            setError("Could not read OpenAI settings from the studio.");
        });
    void refresh();
    const timer = window.setInterval(refresh, 15000);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, []);

  async function perform(action: string, payload: object = {}) {
    setBusy(action);
    setError("");
    setMessage("");
    try {
      if (action === "test" || action === "research-ready")
        setMessage(
          (await integration<{ message: string }>(action, payload)).message,
        );
      else {
        setConnection(await integration<Connection>(action, payload));
        setReplace(false);
        setRemove(false);
        setBilling(false);
        setMessage(
          action === "save"
            ? "Key saved encrypted on the Pi. This browser is unlocked for 4 hours."
            : action === "unlock"
              ? "Song lookup unlocked for 4 hours."
              : action === "remove"
                ? "Saved key removed from this Pi. Revoke it separately in OpenAI if needed."
                : "Song lookup locked.",
        );
      }
    } catch (failure) {
      setError(
        failure instanceof Error ? failure.message : "The operation failed.",
      );
      try {
        setConnection(await integration<Connection>("status"));
      } catch {
        /* Keep the original error. */
      }
    } finally {
      setBusy("");
    }
  }

  function save() {
    const key = keyInput.current?.value || "",
      phrase = phraseInput.current?.value || "";
    const confirm = confirmationInput.current?.value || "";
    if (!connection?.configured && phrase !== confirm) {
      setError("The unlock passphrases do not match.");
      return;
    }
    if (keyInput.current) keyInput.current.value = "";
    if (phraseInput.current) phraseInput.current.value = "";
    if (confirmationInput.current) confirmationInput.current.value = "";
    void perform("save", {
      api_key: key,
      passphrase: phrase,
      billing_acknowledged: billing,
    });
  }

  const canEnter =
    connection?.protected_connection &&
    (connection.configured || connection.local_setup);
  const saving = !connection?.configured || replace;
  return (
    <section className="ai-settings" aria-label="OpenAI song lookup settings">
      <div className="section-heading">
        <div>
          <span className="eyebrow">SONG LOOKUP</span>
          <h2>OpenAI connection</h2>
        </div>
        <span className="badge">
          <LockKeyhole size={14} />{" "}
          {connection?.unlocked
            ? "Unlocked"
            : connection?.configured
              ? "Saved · locked"
              : "Not connected"}
        </span>
      </div>
      <p>
        Connect your OpenAI project for song research. Replicate measures
        musical structure and chords; ElevenLabs aligns the sourced lyrics.
      </p>
      <p className="hint">
        API usage is billed separately from ChatGPT. Research sends the song
        details, and source information to OpenAI, and the selected public album
        audio to Replicate and ElevenLabs. Each service has separate API billing
        or included credits.
      </p>
      {!connection && !error && (
        <p role="status">Reading connection settings…</p>
      )}
      {connection && !canEnter && (
        <div className="notice">
          <strong>
            {connection.protected_connection
              ? "Set up the first key through a local connection."
              : "Use a protected connection before entering credentials."}
          </strong>
          <p>
            Open an SSH tunnel to the Pi, then visit{" "}
            <code>http://127.0.0.1:8081/#/setup?section=openai</code> on that
            computer. Once configured, trusted HTTPS also supports unlocking.
          </p>
          <p className="hint">
            Use HTTPS for network access. First-key setup uses an SSH-protected
            local connection; plain network HTTP cannot accept credentials.
          </p>
        </div>
      )}
      {canEnter && (!connection?.unlocked || replace) && (
        <form
          className="ai-credential-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (saving) save();
            else {
              const phrase = phraseInput.current?.value || "";
              if (phraseInput.current) phraseInput.current.value = "";
              void perform("unlock", { passphrase: phrase });
            }
          }}
        >
          {saving && (
            <label>
              OpenAI project API key
              <input
                ref={keyInput}
                type="password"
                autoComplete="off"
                spellCheck={false}
                autoCapitalize="none"
                maxLength={515}
                required
                placeholder="sk-…"
                disabled={!!busy}
              />
            </label>
          )}
          <label>
            {connection?.configured
              ? "Unlock passphrase"
              : "Create an unlock passphrase"}
            <input
              ref={phraseInput}
              type="password"
              autoComplete={
                connection?.configured ? "current-password" : "new-password"
              }
              minLength={16}
              maxLength={256}
              required
              disabled={!!busy}
            />
          </label>
          {!connection?.configured && (
            <label>
              Confirm unlock passphrase
              <input
                ref={confirmationInput}
                type="password"
                autoComplete="new-password"
                minLength={16}
                maxLength={256}
                required
                disabled={!!busy}
              />
            </label>
          )}
          <p className="hint">
            Use at least 16 characters. The passphrase encrypts the saved key
            and is never saved on the Pi. Forgetting it requires removing the
            encrypted file on the Pi and entering the key again.
          </p>
          {saving && (
            <label className="toggle">
              <input
                type="checkbox"
                checked={billing}
                onChange={(event) => setBilling(event.target.checked)}
                required
                disabled={!!busy}
              />
              I understand that song lookups use separately billed OpenAI API
              usage.
            </label>
          )}
          <div className="actions">
            <button
              className="primary"
              disabled={!!busy || (saving && !billing)}
            >
              {busy
                ? "Working…"
                : saving
                  ? "Save encrypted key"
                  : "Unlock song lookup"}
            </button>
            {replace && (
              <button
                type="button"
                disabled={!!busy}
                onClick={() => setReplace(false)}
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      )}
      {connection?.unlocked && (
        <>
          <div className="actions">
            <button
              disabled={!!busy}
              onClick={() => setReplace((value) => !value)}
            >
              Replace key
            </button>
            <button disabled={!!busy} onClick={() => void perform("lock")}>
              Lock
            </button>
            <button disabled={!!busy} onClick={() => setRemove(true)}>
              Remove saved key…
            </button>
          </div>
          {remove && (
            <div className="notice">
              <p>
                Remove the encrypted key from this Pi and lock all connected
                browsers? This does not revoke the key at OpenAI.
              </p>
              <div className="actions">
                <button
                  disabled={!!busy}
                  onClick={() => void perform("remove", { confirm: true })}
                >
                  Remove and lock all devices
                </button>
                <button disabled={!!busy} onClick={() => setRemove(false)}>
                  Keep key
                </button>
              </div>
            </div>
          )}
          <p>
            <NavLink className="primary" to="/songs">
              Open Songs · research and arrange
            </NavLink>
          </p>
        </>
      )}
      {busy && (
        <p role="status">
          {busy === "lookup"
            ? "Searching sources. This can take up to a minute…"
            : "Updating the connection…"}
        </p>
      )}
      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
      <p>
        Research song runs one cloud workflow: find the song information,
        retrieve an available album recording, check timing quality and prepare
        a draft.
      </p>
      <button
        disabled={!connection?.unlocked || !!busy}
        onClick={() => void perform("research-ready")}
      >
        Check research agent connection
      </button>
      <p className="hint">
        The key is encrypted on the Pi’s system storage, outside recording
        exports and backups. It is never returned to a browser. Locking, session
        expiry after 4 hours or restarting the studio clears the unlocked
        session.
      </p>
      {connection?.protected_connection && (
        <CloudConnections
          unlocked={!!connection.unlocked}
          onOpenAI={() => {
            setReplace(true);
            window.setTimeout(() => keyInput.current?.focus(), 0);
          }}
        />
      )}
    </section>
  );
}
