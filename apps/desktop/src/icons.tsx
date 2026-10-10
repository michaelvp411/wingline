// SPDX-License-Identifier: AGPL-3.0-or-later
// Inline stroke icons (24px grid), so the UI needs no icon package.
const Icon = ({ d }: { d: string }) => (
  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);

export const Search = () => <Icon d="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zm9 2-4-4" />;
export const ChevronUp = () => <Icon d="m6 15 6-6 6 6" />;
export const ChevronDown = () => <Icon d="m6 9 6 6 6-6" />;
export const Minus = () => <Icon d="M5 12h14" />;
export const Pin = () => <Icon d="M12 17v5M9 3h6l-1 6 3 3v2H7v-2l3-3z" />;
export const Close = () => <Icon d="M6 6l12 12M18 6 6 18" />;
