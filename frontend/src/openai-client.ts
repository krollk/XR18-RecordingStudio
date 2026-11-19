export type Connection = {
  configured: boolean;
  ready: boolean;
  migration_required: boolean;
  credential_error?: string | null;
  protected_connection: boolean;
  local_setup: boolean;
  model: string;
  model_label?: string;
};
export type DebugEntry = {
  event: string;
  time: string;
  body: string;
  status?: number;
  truncated?: boolean;
};
export class IntegrationError extends Error {
  constructor(
    message: string,
    public debug?: DebugEntry[],
  ) {
    super(message);
  }
}
// Deliberately separate from the general command/draft machinery: credentials
// must never reach saved drafts, app preferences, history or status broadcasts.
export async function integration<T>(
  action: string,
  payload?: unknown,
): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 200000);
  try {
    const response = await fetch(`/api/openai/${action}`, {
      method: payload === undefined ? "GET" : "POST",
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
      headers:
        payload === undefined
          ? {}
          : { "Content-Type": "application/json", "X-Studio-Client": "1" },
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok)
      throw new IntegrationError(
        result.error || "The OpenAI operation could not be completed.",
        Array.isArray(result.debug) ? result.debug : undefined,
      );
    return result;
  } catch (error) {
    if (controller.signal.aborted)
      throw new Error(
        "The lookup timed out. It may still count towards API usage. Nothing was retried.",
      );
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}
