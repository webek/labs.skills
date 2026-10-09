import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { href, ID_PATTERN } from "../router";
import { Mermaid } from "./Mermaid";

const EXTERNAL = /^(?:[a-z]+:|#|\/\/)/i;

function dirOf(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i + 1);
}

/** Resolves a link relative to the document into a repository path ("docs/a/../b.md" -> "docs/b.md"). */
export function resolvePath(base: string, target: string): string {
  const out: string[] = [];
  for (const part of (dirOf(base) + target.split(/[?#]/)[0]).split("/")) {
    if (part === "..") out.pop();
    else if (part && part !== ".") out.push(part);
  }
  return out.join("/");
}

/** Turns factory IDs outside code spans and existing links into links to the specification view. */
export function linkIds(text: string): string {
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`|\[[^\]]*\]\([^)]*\))/g)
    .map((chunk, i) => (i % 2 === 1 ? chunk : chunk.replace(ID_PATTERN, (id) => `[${id}](${href("spec", { id })})`)))
    .join("");
}

export function Markdown({ text, path = "" }: { text: string; path?: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={(url, key) => {
          if (EXTERNAL.test(url)) return /^(https?:|mailto:|#)/i.test(url) ? url : "";
          const target = resolvePath(path, url);
          if (key === "src") return `/api/files/raw?path=${encodeURIComponent(target)}`;
          return target.endsWith(".md") ? href("spec", { path: target }) : `/api/files/raw?path=${encodeURIComponent(target)}`;
        }}
        components={{
          code({ className, children }) {
            const code = String(children ?? "").replace(/\n$/, "");
            if (className === "language-mermaid") return <Mermaid code={code} />;
            return <code className={className}>{children}</code>;
          },
          a({ href: link, children }) {
            const external = link?.startsWith("http");
            return <a href={link} target={external ? "_blank" : undefined} rel={external ? "noreferrer" : undefined}>{children}</a>;
          },
        }}
      >
        {linkIds(text)}
      </ReactMarkdown>
    </div>
  );
}
