import { useState, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

function CodeBlock({ text, children }: { text: string; children: ReactNode }) {
  const [status, setStatus] = useState("Copy code");

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setStatus("Copied");
    } catch {
      setStatus("Copy failed");
    }
  }

  return (
    <div className="code-block">
      <button type="button" onClick={() => void copy()}>{status}</button>
      <pre>{children}</pre>
    </div>
  );
}

const components: Components = {
  pre({ node, children }) {
    const code = node?.children.find((child) => child.type === "element" && child.tagName === "code");
    const text = code?.type === "element"
      ? code.children.map((child) => child.type === "text" ? child.value : "").join("")
      : "";
    return <CodeBlock text={text.replace(/\n$/, "")}>{children}</CodeBlock>;
  },
};

export function ReplyMarkdown({ content }: { content: string }) {
  return (
    <div className="reply-markdown">
      <Markdown skipHtml remarkPlugins={[remarkGfm]} components={components}>{content}</Markdown>
    </div>
  );
}
