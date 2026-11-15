// Keep saved instrument keys compatible with personal profiles and old mixes.
export function InstrumentIcon({
  kind = "auto",
  name = "",
}: {
  kind?: string;
  name?: string;
}) {
  const text = `${kind === "auto" ? name : kind}`.toLowerCase();
  const type = /voc|mic|overhead/.test(text)
    ? "mic"
    : /guitar|bass|ukulele|strings|violin|cello/.test(text)
      ? "strings"
      : /key|piano/.test(text)
        ? "keys"
        : /drum|kick|snare|tom|percussion|conga|cowbell|hat|cymbal|ride|shaker|tambourine/.test(
              text,
            )
          ? "drums"
          : /play|track|click/.test(text)
            ? "play"
            : /wind|sax|flute|clarinet|trumpet|trombone/.test(text)
              ? "winds"
              : "mixer";
  return (
    <svg
      className="instrument-icon"
      viewBox="0 0 32 32"
      width="28"
      height="28"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {type === "mic" ? (
        <>
          <rect x="12" y="3" width="8" height="16" rx="4" />
          <path d="M8 13v3a8 8 0 0 0 16 0v-3M16 24v5M11 29h10" />
        </>
      ) : type === "strings" ? (
        <>
          <path d="m20 12 7-8 2 2-8 8M17 11c-7-5-7 4-10 5-7 4-2 13 5 11 5-2 1-5 6-8 4-2 4-5-1-8Z" />
          <circle cx="13" cy="20" r="2.5" />
          <path d="m8 25 16-17" />
        </>
      ) : type === "keys" ? (
        <>
          <rect x="3" y="8" width="26" height="18" rx="2" />
          <path d="M9 8v18M16 8v18M23 8v18M7 8v9h4V8M14 8v9h4V8M21 8v9h4V8" />
        </>
      ) : type === "drums" ? (
        <>
          <ellipse cx="16" cy="13" rx="12" ry="5" />
          <path d="M4 13v11c0 7 24 7 24 0V13M8 18v8M16 19v9M24 18v8M5 3l10 9M27 3l-8 9" />
        </>
      ) : type === "play" ? (
        <>
          <rect x="3" y="4" width="26" height="24" rx="3" />
          <path d="m13 10 9 6-9 6Z" />
        </>
      ) : type === "winds" ? (
        <>
          <path d="M9 4h8v12c0 5 8 2 8 2v8c-14 4-16-2-16-10V4ZM17 9h4M17 13h4M5 4h4" />
        </>
      ) : (
        <>
          <path d="M7 4v24M16 4v24M25 4v24" />
          <rect x="4" y="9" width="6" height="6" rx="1" />
          <rect x="13" y="18" width="6" height="6" rx="1" />
          <rect x="22" y="7" width="6" height="6" rx="1" />
        </>
      )}
    </svg>
  );
}

export function groupColor(name: string) {
  const text = name.toLowerCase();
  if (/voc/.test(text)) return 1;
  if (/guitar/.test(text)) return 2;
  if (/bass/.test(text)) return 3;
  if (/drum/.test(text)) return 4;
  if (/effect|fx/.test(text)) return 5;
  if (/ungroup/.test(text)) return 0;
  return 1 + ([...text].reduce((n, c) => n + c.charCodeAt(0), 0) % 6);
}
