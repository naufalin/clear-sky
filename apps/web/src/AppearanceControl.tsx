import { useState } from "react";
import { WorkspaceIcon } from "./WorkspaceIcon";

type Appearance = "system" | "light" | "dark";

export function AppearanceControl() {
  const [appearance, setAppearance] = useState<Appearance>(() => {
    const saved = document.documentElement.dataset.appearance;
    return saved === "light" || saved === "dark" ? saved : "system";
  });

  function change(value: string) {
    const next = value === "light" || value === "dark" ? value : "system";
    document.documentElement.dataset.appearance = next;
    setAppearance(next);
    try {
      localStorage.setItem("clear-sky.appearance", next);
    } catch {
      // The selection still applies when storage is unavailable.
    }
  }

  return (
    <label className="icon-button appearance-control">
      <WorkspaceIcon name={appearance === "light" ? "sun" : appearance === "dark" ? "moon" : "screen"} />
      <select aria-label="Appearance" title="Appearance" value={appearance}
        onChange={(event) => change(event.currentTarget.value)}>
        <option value="system">System</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </label>
  );
}
