export type PersonalMix = {
  version: 1;
  source: { name: string; model: string };
  inputNames: string[];
  levels: number[];
  groups: { id: string; name: string; members: number[]; icon: string }[];
  me: number[];
  meGroups: string[];
  inputIcons: Record<string, string>;
  controls: {
    baseLevels: number[];
    groupGains: Record<string, number>;
    groupRestoreGains: Record<string, number>;
    balance: number;
  };
};
export type SavedPersonalMix = { id: string; name: string; mix: PersonalMix };
export const balanceText = (balance: number) =>
  balance === 0
    ? "Centre"
    : `${Math.round(Math.abs(balance) * 100)}% toward ${balance > 0 ? "Me" : "Band"}`;
