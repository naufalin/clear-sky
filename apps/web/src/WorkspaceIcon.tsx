const paths = {
  settings: "M4 6h16M4 12h16M4 18h16M9 4v4m6 2v4m-4 2v4",
  plug: "M8 3v5m8-5v5M6 8h12v3a6 6 0 0 1-12 0V8Zm6 9v4",
  sidebar: "M4 5h16v14H4zM9 5v14",
  compare: "M3 5h7v14H3zM14 5h7v14h-7z",
  plus: "M12 5v14M5 12h14",
  search: "m20 20-4.5-4.5M17 11a6 6 0 1 1-12 0 6 6 0 0 1 12 0Z",
  rename: "m5 16-1 4 4-1L20 7l-3-3L5 16Zm10-10 3 3",
  copy: "M8 8h12v12H8zM16 4H4v12",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  check: "m5 12 4 4 10-10",
  reuse: "M5 11h10a4 4 0 0 1 0 8h-2M9 7l-4 4 4 4",
  chart: "M5 4v15h15M9 15v-4M13 15V7M17 15v-6",
  sparkle: "M12 2v4m0 12v4M2 12h4m12 0h4M6 6l3 3m6 6 3 3M18 6l-3 3m-6 6-3 3",
  send: "M12 19V5m-6 6 6-6 6 6",
  stop: "M7 7h10v10H7z",
  close: "m6 6 12 12M18 6 6 18",
  logout: "M10 5H5v14h5m4-12 5 5-5 5m5-5H9",
  chevron: "m6 9 6 6 6-6",
  sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5m-2 7a5 5 0 1 1-10 0 5 5 0 0 1 10 0Z",
  moon: "M20 15a8.5 8.5 0 0 1-11-11 8.5 8.5 0 1 0 11 11Z",
  screen: "M4 5h16v11H4zM9 20h6m-3-4v4",
} as const;

export function WorkspaceIcon({ name }: { name: keyof typeof paths }) {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}
