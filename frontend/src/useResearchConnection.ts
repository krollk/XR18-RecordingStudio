import { useEffect, useState } from 'react';
import { integration, type Connection } from './openai-client';
export function useResearchConnection() {
  const [state, setState] = useState<{ available:boolean; keyReady?:boolean; message:string; unavailable_providers?:string[] }>({ available:false, message:'Checking research connection…' });
  useEffect(() => {
    let active = true, pending = false;
    async function check() {
      if (pending) return;
      pending = true;
      try {
        const connection = await integration<Connection>('status');
        const result = connection.ready
          ? await integration<{ available:boolean; message:string; unavailable_providers?:string[] }>('research-ready', {})
          : { available:false, message: connection.credential_error ?? (!connection.protected_connection
            ? 'Open Studio over HTTPS to use Song lookup.' : connection.migration_required
            ? 'Migrate the saved key once in Setup → Song lookup.'
            : 'Connect an OpenAI project key in Setup → Song lookup.') };
        if (active) setState({ ...result, keyReady:connection.ready });
      } catch (error) {
        if (active) setState({ available:false, message:error instanceof Error ? error.message : 'Research agent unavailable.' });
      } finally { pending = false; }
    }
    void check();
    const timer = window.setInterval(check, 60000);
    window.addEventListener('focus', check);
    return () => { active = false; window.clearInterval(timer); window.removeEventListener('focus', check); };
  }, []);
  return state;
}
