import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Studio } from "./Studio";
import { Workbench } from "./Workbench";
import { Notebook } from "./Notebook";
import "./workspace.css";
import "./picker.css";

const variants = [Studio, Workbench, Notebook];
const names = ["Studio", "Workbench", "Notebook"];

function Picker() {
  const [index, setIndex] = useState(() => {
    const selected = Number(new URLSearchParams(location.search).get("v"));
    return Number.isInteger(selected) && selected >= 1 && selected <= variants.length ? selected - 1 : 0;
  });
  const picker = useRef<HTMLElement>(null);
  const highlight = useRef<HTMLSpanElement>(null);
  const items = useRef<Array<HTMLButtonElement | null>>([]);
  const Variant = variants[index];

  useLayoutEffect(() => {
    function moveHighlight() {
      const item = items.current[index];
      if (!item || !highlight.current) return;
      highlight.current.style.width = item.offsetWidth + "px";
      highlight.current.style.transform = "translateX(" + item.offsetLeft + "px)";
    }
    moveHighlight();
    const url = new URL(location.href);
    url.searchParams.set("v", String(index + 1));
    history.replaceState(null, "", url);
    window.addEventListener("resize", moveHighlight);
    return () => window.removeEventListener("resize", moveHighlight);
  }, [index]);

  useEffect(() => {
    let second: number;
    const first = requestAnimationFrame(() => {
      second = requestAnimationFrame(() => picker.current?.setAttribute("data-ready", ""));
    });
    const select = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (!target || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const num = Number.parseInt(event.key, 10);
      if (num >= 1 && num <= variants.length) setIndex(num - 1);
      else if (event.key === "ArrowRight") setIndex((current) => (current + 1) % variants.length);
      else if (event.key === "ArrowLeft") setIndex((current) => (current - 1 + variants.length) % variants.length);
    };
    document.addEventListener("keydown", select);
    return () => {
      cancelAnimationFrame(first);
      cancelAnimationFrame(second);
      document.removeEventListener("keydown", select);
    };
  }, []);

  return (
    <div className="proto-stage" data-variant={names[index].toLowerCase()}>
      <nav ref={picker} className="proto-picker" aria-label="Prototype variants" data-position="top">
        <span ref={highlight} className="proto-picker-highlight" aria-hidden="true"></span>
        {names.map((name, i) => (
          <button
            key={name}
            ref={(item) => { items.current[i] = item; }}
            className="proto-picker-item"
            data-active={i === index ? "" : undefined}
            aria-current={i === index ? "true" : undefined}
            onClick={() => setIndex(i)}
          >{name}</button>
        ))}
      </nav>
      <Variant key={index} />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<Picker />);
