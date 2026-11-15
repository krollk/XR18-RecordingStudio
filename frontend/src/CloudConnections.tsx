import { useEffect, useRef, useState } from "react";
import { integration } from "./openai-client";

type Service = {
  id: string;
  name: string;
  purpose: string;
  configured: boolean;
  label?: string;
  fingerprint?: string;
  updated_at?: string;
  storage?: string;
  console_url: string;
  permissions?: string;
  reachable?: boolean;
  checked_at?: string;
  error?: string;
};
type Inventory = {
  services: Service[];
  public_sources: { name: string; purpose: string }[];
};

export function CloudConnections({
  unlocked,
  onOpenAI,
}: {
  unlocked: boolean;
  onOpenAI: () => void;
}) {
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [editing, setEditing] = useState<Service | null>(null);
  const [removing, setRemoving] = useState<Service | null>(null);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const keyInput = useRef<HTMLInputElement>(null);
  const phraseInput = useRef<HTMLInputElement>(null);
  const active = useRef(true);
  async function refresh() {
    const value = await integration<Inventory>("connections", {});
    if (active.current) setInventory(value);
  }
  useEffect(() => {
    active.current = true;
    void refresh().catch((e) => active.current && setError(e.message));
    return () => {
      active.current = false;
    };
  }, [unlocked]);
  useEffect(() => {
    if (!unlocked) {
      setEditing(null);
      setRemoving(null);
    }
  }, [unlocked]);
  async function perform(
    action: string,
    service: Service,
    payload: object = {},
  ) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await integration<{ message: string }>(action, {
        provider: service.id,
        ...payload,
      });
      if (!active.current) return;
      setMessage(result.message);
      setEditing(null);
      setRemoving(null);
      await refresh();
    } catch (e) {
      if (active.current)
        setError(e instanceof Error ? e.message : "Connection update failed.");
    } finally {
      if (active.current) setBusy(false);
    }
  }
  function submit() {
    const service = editing || removing;
    if (!service) return;
    const passphrase = phraseInput.current?.value || "",
      key = keyInput.current?.value || "";
    if (phraseInput.current) phraseInput.current.value = "";
    if (keyInput.current) keyInput.current.value = "";
    void perform(
      editing ? "connection-save" : "connection-remove",
      service,
      editing
        ? { api_key: key, passphrase, label }
        : { passphrase, confirm: true },
    );
  }
  return (
    <div className="cloud-connections" aria-label="Connected song services">
      <h3>Connected services and keys</h3>
      <p>
        Research uses the services below. Each has its own key and billing.
        Public lyric and audio sources do not use an API key.
      </p>
      {!inventory && !error && <p role="status">Reading connected services…</p>}
      <div className="cloud-service-list">
        {inventory?.services.map((service) => (
          <article key={service.id} className="cloud-service">
            <div className="section-heading">
              <h4>{service.name}</h4>
              <span className="badge">
                {service.error
                  ? "Needs attention"
                  : service.configured
                    ? "Key saved"
                    : "Not connected"}
              </span>
            </div>
            <p>{service.purpose}</p>
            {service.configured && (
              <dl>
                <dt>Key label</dt>
                <dd>{service.label || "Saved key"}</dd>
                <dt>Key fingerprint</dt>
                <dd>
                  <code>{service.fingerprint || "Unlock to view"}</code>
                </dd>
                {service.updated_at && (
                  <>
                    <dt>Saved or rotated</dt>
                    <dd>{new Date(service.updated_at).toLocaleString()}</dd>
                  </>
                )}
                <dt>Storage</dt>
                <dd>{service.storage}</dd>
                <dt>{service.id === "openai" ? "Research readiness" : "Connection check"}</dt>
                <dd>
                  {service.id === "openai"
                    ? "Use Check research agent connection above."
                    : service.checked_at
                    ? `${service.reachable ? "Passed" : "Failed"} · ${new Date(service.checked_at).toLocaleString()}`
                    : "Not checked in this session"}
                </dd>
              </dl>
            )}
            {service.error && <p className="error-text">{service.error}</p>}
            <div className="actions">
              {service.id === "openai" ? (
                <button
                  type="button"
                  disabled={!unlocked || busy}
                  onClick={onOpenAI}
                >
                  Replace OpenAI key above
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={!unlocked || busy || !service.configured}
                    onClick={() => void perform("connection-test", service)}
                  >
                    Check connection
                  </button>
                  <button
                    type="button"
                    disabled={!unlocked || busy}
                    onClick={() => {
                      setEditing(service);
                      if (keyInput.current) keyInput.current.value = "";
                      if (phraseInput.current) phraseInput.current.value = "";
                      setRemoving(null);
                      setLabel(service.label || `XR18-${service.name}`);
                      setError("");
                    }}
                  >
                    {service.configured ? "Replace key" : "Connect key"}
                  </button>
                  {service.configured && (
                    <button
                      type="button"
                      disabled={!unlocked || busy}
                      onClick={() => {
                        setRemoving(service);
                        if (keyInput.current) keyInput.current.value = "";
                        if (phraseInput.current) phraseInput.current.value = "";
                        setEditing(null);
                        setError("");
                      }}
                    >
                      Disconnect…
                    </button>
                  )}
                </>
              )}
              <a href={service.console_url} target="_blank" rel="noreferrer">
                Manage keys at {service.name}
              </a>
            </div>
          </article>
        ))}
      </div>
      {(editing || removing) && (
        <form
          className="ai-credential-form cloud-key-form"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <h4>
            {editing
              ? `Replace ${editing.name} connection`
              : `Disconnect ${removing!.name}`}
          </h4>
          {editing ? (
            <>
              <p>
                Create a replacement key at {editing.name}, then enter it here.
                The Pi checks it before replacing the saved key. After success,
                revoke the old key at the provider.
              </p>
              <p className="hint">Required access: {editing.permissions}</p>
              <label>
                Key label
                <input
                  value={label}
                  maxLength={80}
                  required
                  disabled={busy}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </label>
              <label>
                New API key
                <input
                  ref={keyInput}
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  autoCapitalize="none"
                  maxLength={512}
                  required
                  disabled={busy}
                />
              </label>
            </>
          ) : (
            <p>
              This removes only the saved {removing!.name} connection from the
              Pi. Songs and recordings are preserved. Revoke the key separately
              at the provider.
            </p>
          )}
          <label>
            Song lookup passphrase
            <input
              ref={phraseInput}
              type="password"
              autoComplete="current-password"
              minLength={16}
              maxLength={256}
              required
              disabled={busy}
            />
          </label>
          <div className="actions">
            <button className="primary" disabled={busy}>
              {busy
                ? "Checking…"
                : editing
                  ? "Check and save encrypted key"
                  : "Disconnect this service"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setEditing(null);
                setRemoving(null);
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      {!unlocked && (
        <p className="hint">
          Unlock Song lookup above to check or change connections.
        </p>
      )}
      <p className="hint">
        Fingerprints identify saved keys without exposing them. Replacement keys
        take effect on the next research job; no Pi restart is needed.
      </p>
      {inventory?.public_sources.map((source) => (
        <p className="hint" key={source.name}>
          <strong>{source.name}</strong> · {source.purpose} · No key required
        </p>
      ))}
      {message && <p role="status">{message}</p>}
      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
