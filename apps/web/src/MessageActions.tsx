import { useEffect, useRef, useState } from "react";
import { type Message } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";

export function MessageActions({ message, onReuse, reuseDisabled }: {
  message: Message;
  onReuse: (content: string) => void;
  reuseDisabled: boolean;
}) {
  const [feedback, setFeedback] = useState("");
  const feedbackTimer = useRef<number>(undefined);
  const copyLabel = message.role === "user" ? "Copy message" : "Copy reply";

  useEffect(() => () => window.clearTimeout(feedbackTimer.current), []);

  async function copy() {
    let result: string;
    try {
      await navigator.clipboard.writeText(message.content);
      result = "Copied";
    } catch {
      result = "Could not copy";
    }
    window.clearTimeout(feedbackTimer.current);
    setFeedback(result);
    feedbackTimer.current = window.setTimeout(() => setFeedback(""), 3000);
  }

  return (
    <div className="message-actions">
      <span role="status" className={feedback === "Could not copy" ? "message-copy-error" : "visually-hidden"}>
        {feedback}
      </span>
      {message.role === "user" && <button type="button" aria-label="Reuse prompt" title="Reuse prompt"
        disabled={reuseDisabled} onClick={() => onReuse(message.content)}>
        <WorkspaceIcon name="reuse" />
      </button>}
      <button type="button" aria-label={copyLabel} title={feedback === "Copied" ? feedback : copyLabel}
        data-copied={feedback === "Copied"} onClick={() => void copy()}>
        <WorkspaceIcon name={feedback === "Copied" ? "check" : "copy"} />
      </button>
    </div>
  );
}
