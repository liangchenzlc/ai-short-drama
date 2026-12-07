import { instructionBody } from '@host/features/skills/library/skill-model';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

type SkillMarkdownPreviewProps = {
  currentPath: string;
  content: string;
  availablePaths: Set<string>;
  onOpenLocalPath: (path: string) => void;
};

function resolveLocalPath(currentPath: string, href: string): string | null {
  if (!href || /^(?:https?:|mailto:|#)/i.test(href)) return null;
  const clean = decodeURIComponent(href.split('#')[0]);
  if (!clean) return null;
  const baseParts = currentPath.split('/').slice(0, -1);
  for (const part of clean.split('/')) {
    if (!part || part === '.') continue;
    if (part === '..') baseParts.pop();
    else baseParts.push(part);
  }
  return baseParts.join('/');
}

export function SkillMarkdownPreview({
  currentPath,
  content,
  availablePaths,
  onOpenLocalPath,
}: SkillMarkdownPreviewProps) {
  const body = instructionBody(content);
  return (
    <div className="skillMarkdownPreview">
      <div className="skillMarkdownArticle">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            a: ({ href, children, ...props }) => {
              const local = href ? resolveLocalPath(currentPath, href) : null;
              if (local && availablePaths.has(local)) {
                return (
                  <button
                    type="button"
                    className="skillMarkdownLocalLink"
                    onClick={() => onOpenLocalPath(local)}
                  >
                    {children}
                  </button>
                );
              }
              return (
                <a href={href} target="_blank" rel="noreferrer" {...props}>
                  {children}
                </a>
              );
            },
          }}
        >
          {body}
        </Markdown>
      </div>
    </div>
  );
}
