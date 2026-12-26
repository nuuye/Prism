import { Children, cloneElement, Fragment, isValidElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

interface MarkdownMessageProps {
  content: string;
}

const BR_TAG_RE = /<br\s*\/?>/gi;

/** Convertit proprement les balises `<br>` écrites par les LLMs (souvent dans les tableaux) en vrais sauts de ligne React sans activer de HTML brut. */
function renderWithLineBreaks(node: ReactNode): ReactNode {
  return Children.map(node, (child, idx) => {
    if (typeof child === "string") {
      if (!BR_TAG_RE.test(child)) {
        BR_TAG_RE.lastIndex = 0;
        return child;
      }
      BR_TAG_RE.lastIndex = 0;
      const parts = child.split(BR_TAG_RE);
      return (
        <Fragment key={idx}>
          {parts.map((part, partIdx) => (
            <Fragment key={partIdx}>
              {partIdx > 0 && <br />}
              {part}
            </Fragment>
          ))}
        </Fragment>
      );
    }
    if (isValidElement<{ children?: ReactNode }>(child)) {
      if (child.type === "code" || child.type === "pre") {
        return child;
      }
      if (child.props.children !== undefined) {
        return cloneElement(child, {
          children: renderWithLineBreaks(child.props.children),
        });
      }
    }
    return child;
  });
}

export function MarkdownMessage({ content }: MarkdownMessageProps) {
  return (
    <div className="text-[14px] leading-relaxed text-[var(--text-primary)] space-y-2.5 break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <h1 className="text-base font-semibold text-[var(--text-primary)] mt-3 mb-1.5">
              {children}
            </h1>
          ),
          h2: ({ children }) => (
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)] mt-3 mb-1">
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3 className="text-sm font-semibold text-[var(--accent-text)] mt-2.5 mb-1">
              {children}
            </h3>
          ),
          p: ({ children }) => (
            <p className="leading-relaxed">{renderWithLineBreaks(children)}</p>
          ),
          ul: ({ children }) => (
            <ul className="list-disc pl-5 space-y-1">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="list-decimal pl-5 space-y-1">{children}</ol>
          ),
          li: ({ children }) => (
            <li className="leading-relaxed">{renderWithLineBreaks(children)}</li>
          ),
          a: ({ href, children }) => (
            <a
              href={href}
              target="_blank"
              rel="noreferrer"
              className="text-[var(--accent)] underline decoration-[var(--accent-border)] hover:text-[var(--accent-hover)]"
            >
              {children}
            </a>
          ),
          blockquote: ({ children }) => (
            <blockquote className="border-l-2 border-[var(--accent)] pl-3 py-0.5 text-[var(--text-secondary)] italic bg-[var(--bg-subtle)] rounded-r">
              {renderWithLineBreaks(children)}
            </blockquote>
          ),
          code: ({ className, children, ...props }) => {
            const isBlock = Boolean(className);
            if (!isBlock) {
              return (
                <code
                  className="rounded bg-[var(--bg-code)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--accent-text)] border border-[var(--border-subtle)]"
                  {...props}
                >
                  {children}
                </code>
              );
            }
            return (
              <code
                className={`font-mono text-xs text-[var(--text-primary)] ${className ?? ""}`}
                {...props}
              >
                {children}
              </code>
            );
          },
          pre: ({ children }) => (
            <pre className="overflow-x-auto rounded-xl bg-[var(--bg-code)] border border-[var(--border-subtle)] p-3.5 text-xs my-2">
              {children}
            </pre>
          ),
          table: ({ children }) => (
            <div className="overflow-x-auto my-2">
              <table className="w-full border-collapse text-xs">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-left font-medium text-[var(--text-primary)]">
              {renderWithLineBreaks(children)}
            </th>
          ),
          td: ({ children }) => (
            <td className="border border-[var(--border-subtle)] px-2.5 py-1.5 text-[var(--text-secondary)] align-top">
              {renderWithLineBreaks(children)}
            </td>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
