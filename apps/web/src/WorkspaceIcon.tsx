const paths = {
  sidebar: "M4 5h16v14H4zM9 5v14",
  plus: "M12 5v14M5 12h14",
  search: "m20 20-4.5-4.5M17 11a6 6 0 1 1-12 0 6 6 0 0 1 12 0Z",
  rename: "m5 16-1 4 4-1L20 7l-3-3L5 16Zm10-10 3 3",
  chart: "M5 4v15h15M9 15v-4M13 15V7M17 15v-6",
  sparkle: "M12 2v4m0 12v4M2 12h4m12 0h4M6 6l3 3m6 6 3 3M18 6l-3 3m-6 6-3 3",
  send: "M12 19V5m-6 6 6-6 6 6",
  stop: "M7 7h10v10H7z",
  close: "m6 6 12 12M18 6 6 18",
} as const;

export function WorkspaceIcon({ name }: { name: keyof typeof paths }) {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}
