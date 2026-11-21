import { useToast } from "./Feedback";
import { useEffect, useRef, useState } from "react";
import "./openai-settings.css";
import { NavLink } from "react-router-dom";
import { integration, type Connection } from "./openai-client";
import { CloudConnections } from "./CloudConnections";

export function OpenAISettings() {
  const [connection, setConnection] = useState<Connection | null>(null);
  const [busy, setBusy] = useState("");
  const [billing, setBilling] = useState(false);
  const [replace, setReplace] = useState(false);
  const [remove, setRemove] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [keyRevision, setKeyRevision] = useState(0);
  const keyInput = useRef<HTMLInputElement>(null);
  const phraseInput = useRef<HTMLInputElement>(null);
  const { show } = useToast();

  useEffect(() => {
    let active = true;
    const refresh = () => {
      void integration<Connection>("status").then(value => {
        if (!active) return;
        setConnection(value);
        setLoadFailed(false);
      }).catch(() => {
        if (active) setLoadFailed(true);
      });
    };
    refresh();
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
    try {
      if (action === "research-ready") {
        const result = await integration<{ available: boolean; message: string }>(action, payload);
        show(result.message, result.available ? "info" : "error");
      } else {
        setConnection(await integration<Connection>(action, payload));
        setKeyRevision(value => value + 1);
        setReplace(false);
        setRemove(false);
        setBilling(false);
        show(action === "remove" ? "OpenAI key removed from this Pi." : "Song lookup is ready.", "success");
      }
    } catch (failure) {
      show(failure instanceof Error ? failure.message : "The operation failed.", "error");
    } finally {
      setBusy("");
    }
  }

  const canManage = !!connection?.local_setup;
  const saving = canManage && (!connection?.configured || replace);
  return (
    <section className="ai-settings" aria-label="OpenAI song lookup settings">
      <div className="section-heading">
        <div>
          <span className="eyebrow">SONG LOOKUP</span>
          <h2>OpenAI connection</h2>
        </div>
        {connection && <span className="badge">
          {connection.ready ? "Ready" : connection.migration_required ? "Migration needed" :
            connection.configured ? "Saved key unavailable" : "Not connected"}
        </span>}
      </div>
      <p>
        Connect your OpenAI project for song research. Replicate measures
        musical structure and chords. ElevenLabs aligns sourced lyrics.
      </p>
      <p className="hint">
        Each provider bills separately. Research sends song details and sources
        to OpenAI, and the selected public album audio to Replicate and ElevenLabs.
      </p>
      {!connection && (
        <p role="status">{loadFailed ? "Could not read connection settings. Retrying…" : "Reading connection settings…"}</p>
      )}
      {connection && !canManage && (
        <p className="hint">
          To add, replace or remove keys, open Setup over an SSH tunnel to the Pi at{" "}
          <code>http://127.0.0.1:8081/#/setup?section=openai</code>.
        </p>
      )}
      {connection?.credential_error && <p className="error-text">{connection.credential_error}</p>}
      {connection?.migration_required && connection.protected_connection && !saving && (
        <form className="ai-credential-form" onSubmit={event => {
          event.preventDefault();
          const passphrase = phraseInput.current?.value || "";
          if (phraseInput.current) phraseInput.current.value = "";
          void perform("migrate", { passphrase });
        }}>
          <p>Enter the old passphrase once to move the saved key to the Pi’s credential vault.</p>
          <label>
            Existing passphrase
            <input ref={phraseInput} type="password" autoComplete="current-password"
              minLength={16} maxLength={256} required disabled={!!busy} />
          </label>
          <div className="actions">
            <button className="primary" disabled={!!busy}>Migrate saved key</button>
          </div>
        </form>
      )}
      {saving && (
        <form className="ai-credential-form" onSubmit={event => {
          event.preventDefault();
          const api_key = keyInput.current?.value || "";
          if (keyInput.current) keyInput.current.value = "";
          void perform("save", { api_key, billing_acknowledged: billing });
        }}>
          <label>
            OpenAI project API key
            <input ref={keyInput} type="password" autoComplete="off" spellCheck={false}
              autoCapitalize="none" maxLength={515} required placeholder="sk-…" disabled={!!busy} />
          </label>
          <label className="toggle">
            <input type="checkbox" checked={billing} onChange={event => setBilling(event.target.checked)}
              required disabled={!!busy} />
            I understand that song research uses separately billed provider APIs.
          </label>
          <div className="actions">
            <button className="primary" disabled={!!busy || !billing}>Save encrypted key</button>
            {replace && <button type="button" disabled={!!busy} onClick={() => setReplace(false)}>Cancel</button>}
          </div>
        </form>
      )}
      {canManage && connection?.configured && (
        <div className="actions">
          <button disabled={!!busy || replace} onClick={() => setReplace(true)}>Replace key</button>
          <button disabled={!!busy} onClick={() => setRemove(true)}>Remove saved key…</button>
        </div>
      )}
      {remove && (
        <div className="notice">
          <p>Remove the saved project key from this Pi? Revoke it separately at OpenAI if needed.</p>
          <div className="actions">
            <button disabled={!!busy} onClick={() => void perform("remove", { confirm: true })}>Remove key</button>
            <button disabled={!!busy} onClick={() => setRemove(false)}>Keep key</button>
          </div>
        </div>
      )}
      {busy && <p role="status">Updating the connection…</p>}
      <div className="actions">
        {connection?.ready && <NavLink className="button primary" to="/songs">Open Songs · research and arrange</NavLink>}
        <button disabled={!connection?.ready || !!busy} onClick={() => void perform("research-ready")}>
          Check research agent connection
        </button>
      </div>
      <p className="hint">
        The Pi stores the key encrypted outside recordings and backups. The browser can use
        Song lookup over a protected connection after setup, including after a restart.
      </p>
      {connection?.protected_connection && (
        <CloudConnections key={keyRevision} ready={connection.ready} canManage={canManage} onOpenAI={() => {
          setReplace(true);
          window.setTimeout(() => keyInput.current?.focus(), 0);
        }} />
      )}
    </section>
  );
}
