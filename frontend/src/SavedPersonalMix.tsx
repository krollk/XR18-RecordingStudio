import { dbText, picture } from "./DeskControls";
import { balanceText, type PersonalMix } from "./personal-mix";

export function SavedPersonalMixDetails({ mix }: { mix: PersonalMix }) {
  const me = new Set(mix.me);
  const grouped = new Set(mix.groups.flatMap((g) => g.members));
  const remaining = mix.inputNames
    .map((_, i) => i)
    .filter((i) => !grouped.has(i));
  const groups = remaining.length
    ? [
        ...mix.groups,
        {
          id: "ungrouped",
          name: "Ungrouped",
          members: remaining,
          icon: "mixer",
        },
      ]
    : mix.groups;
  for (const g of mix.groups)
    if (mix.meGroups.includes(g.id)) g.members.forEach((i) => me.add(i));
  if (mix.meGroups.includes("ungrouped"))
    mix.inputNames.forEach((_, i) => {
      if (!grouped.has(i)) me.add(i);
    });
  return (
    <>
      <dl className="member-facts">
        <div>
          <dt>Source mixer</dt>
          <dd>
            {mix.source.name} <span>{mix.source.model}</span>
          </dd>
        </div>
        <div>
          <dt>More Me</dt>
          <dd>{balanceText(mix.controls.balance)}</dd>
        </div>
        {mix.outputEq && (
          <div>
            <dt>Saved output EQ</dt>
            <dd>Aux {mix.outputEq.sourceBus} · {mix.outputEq.mode} · {mix.outputEq.enabled ? "On" : "Bypassed"}</dd>
          </div>
        )}
        <div>
          <dt>Me selection</dt>
          <dd>
            {me.size
              ? [...me]
                  .sort((a, b) => a - b)
                  .map((i) => mix.inputNames[i])
                  .join(", ")
              : "No inputs selected"}
          </dd>
        </div>
      </dl>
      <details className="inline-details" open>
        <summary>Group settings ({groups.length})</summary>
        {groups.length ? (
          <ul className="saved-group-list">
            {groups.map((g) => {
              const gain = mix.controls.groupGains[g.id] ?? 0;
              const restore = mix.controls.groupRestoreGains[g.id];
              return (
                <li key={g.id}>
                  <div>
                    <span aria-hidden="true">{picture(g.icon, g.name)}</span>{" "}
                    <strong>{g.name}</strong>
                    <span className="badge">
                      {gain <= -60 ? "Off" : `${dbText(gain)} dB`}
                    </span>
                  </div>
                  <p>
                    {g.members.length
                      ? g.members
                          .map((i) => `${i + 1}. ${mix.inputNames[i]}`)
                          .join(", ")
                      : "No inputs"}
                  </p>
                  {restore !== undefined && (
                    <p>Restore gain: {dbText(restore)} dB</p>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="hint">No personal groups saved.</p>
        )}
      </details>
      <details className="inline-details">
        <summary>Input settings ({mix.inputNames.length})</summary>
        <p className="hint">
          Send includes groups and More Me. Base is the member’s saved input
          level.
        </p>
        <div
          className="table-scroll"
          role="region"
          aria-label="Saved input settings"
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <th>Input</th>
                <th>Base</th>
                <th>Send</th>
              </tr>
            </thead>
            <tbody>
              {mix.inputNames.map((name, i) => (
                <tr key={i}>
                  <td>
                    <span aria-hidden="true">
                      {picture(mix.inputIcons[String(i)] ?? "auto", name)}
                    </span>{" "}
                    {i + 1}. {name}{" "}
                    {me.has(i) && <span className="badge">Me</span>}
                  </td>
                  <td>{dbText(mix.controls.baseLevels[i])}</td>
                  <td>{dbText(mix.levels[i])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}
