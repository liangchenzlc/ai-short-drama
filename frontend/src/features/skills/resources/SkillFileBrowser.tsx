import { errorMessage } from '@host/api/http';
import { instructionBody, skillFileTree } from '@host/features/skills/library/skill-model';
import { SkillMarkdownPreview } from '@host/features/skills/resources/skillMarkdownPreview';
import { readSkillResourceText } from '@host/features/skills/resources/skill-resource';
import { useStudioMessage } from '@host/shared/ui/StudioFeedback';
import type { SkillFileNode, SkillResourceItem } from '@host/types/skills/library/skill-model';
import { Button, Segmented, Skeleton, Splitter } from 'antd';
import { Check, ChevronDown, ChevronRight, Copy, FileCode2, FileJson, FileText, Folder, FolderOpen, Image as ImageIcon } from 'lucide-react';
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';

const SkillCodeViewer = lazy(() => import('./SkillCodeViewer'));

type SkillFileBrowserProps = {
  identity: string;
  skillId?: string;
  instructions: string;
  sourceMarkdown?: string | null;
  defaultView?: 'preview' | 'source';
  resources: SkillResourceItem[];
};

function collectFolderKeys(nodes: SkillFileNode[]): string[] {
  const keys: string[] = [];
  for (const node of nodes) {
    if (!node.isLeaf) {
      keys.push(node.key);
      if (node.children) keys.push(...collectFolderKeys(node.children));
    }
  }
  return keys;
}

function FileIcon({ path }: { path: string }) {
  if (/\.(png|jpe?g|webp)$/i.test(path)) return <ImageIcon size={14} />;
  if (/\.jsonl?$/i.test(path)) return <FileJson size={14} />;
  if (/\.(py|js|mjs|ts|tsx|sh|html|css|ya?ml)$/i.test(path)) return <FileCode2 size={14} />;
  return <FileText size={14} />;
}

export function SkillFileBrowser({
  identity,
  skillId,
  instructions,
  sourceMarkdown,
  defaultView = 'preview',
  resources,
}: SkillFileBrowserProps) {
  return (
    <FileBrowser
      key={identity}
      skillId={skillId}
      instructions={instructions}
      sourceMarkdown={sourceMarkdown}
      defaultView={defaultView}
      resources={resources}
    />
  );
}

function FileBrowser({
  skillId,
  instructions,
  sourceMarkdown,
  defaultView,
  resources,
}: Omit<SkillFileBrowserProps, 'identity'>) {
  const tree = useMemo(() => skillFileTree(['SKILL.md', ...resources.map((item) => item.path)]), [resources]);
  const [selected, setSelected] = useState('SKILL.md');
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(collectFolderKeys(tree)));
  const [viewMode, setViewMode] = useState<'preview' | 'source'>(defaultView ?? 'preview');
  const [copied, setCopied] = useState(false);
  const [result, setResult] = useState<{ path: string; content: string } | null>(null);
  const [issue, setIssue] = useState('');
  const [revision, setRevision] = useState(0);

  const cache = useRef(new Map<string, string>());
  const positions = useRef(new Map<string, { top: number; left: number }>());
  const message = useStudioMessage();

  const availablePaths = useMemo(
    () => new Set(['SKILL.md', ...resources.map((item) => item.path)]),
    [resources],
  );
  const resource = resources.find((item) => item.path === selected);
  const immediate = selected === 'SKILL.md' ? sourceMarkdown ?? instructionBody(instructions) : resource?.content;
  const content = immediate ?? (result?.path === selected ? result.content : null);
  const isMarkdown = /\.md$/i.test(selected);
  const isImage = resource?.kind === 'image';

  useEffect(() => {
    setIssue('');
    if ((immediate !== null && immediate !== undefined) || !resource || !skillId) return;
    const key = `${resource.origin_version}:${resource.path}:${resource.checksum_sha256 ?? ''}`;
    const cached = cache.current.get(key);
    if (cached !== undefined) {
      setResult({ path: selected, content: cached });
      return;
    }
    const controller = new AbortController();
    readSkillResourceText(skillId, resource, controller.signal)
      .then((value) => {
        if (controller.signal.aborted) return;
        cache.current.set(key, value);
        setResult({ path: selected, content: value });
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setIssue(errorMessage(cause));
      });
    return () => controller.abort();
  }, [selected, immediate, resource, skillId, revision]);

  function toggleFolder(key: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function handleCopy() {
    if (content === null || content === undefined) return;
    void navigator.clipboard.writeText(content).then(
      () => {
        setCopied(true);
        message.success('已复制文件内容', 'skill-copy');
        window.setTimeout(() => setCopied(false), 1500);
      },
      (cause) => message.error(errorMessage(cause)),
    );
  }

  function renderNodes(nodes: SkillFileNode[], depth = 0) {
    return nodes.map((node) => {
      const isOpen = expanded.has(node.key);
      const isActive = node.isLeaf && selected === node.key;
      return (
        <div key={node.key} className="skillTreeNode">
          <button
            type="button"
            className={`skillTreeRow${isActive ? ' isSelected' : ''}`}
            style={{ paddingLeft: `${10 + depth * 14}px` }}
            aria-current={isActive ? 'true' : undefined}
            aria-expanded={!node.isLeaf ? isOpen : undefined}
            title={node.key}
            onClick={() => {
              if (node.isLeaf) {
                setSelected(node.key);
                setIssue('');
              } else {
                toggleFolder(node.key);
              }
            }}
          >
            {!node.isLeaf ? (
              <>
                <span className="skillTreeChevron" aria-hidden="true">
                  {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                </span>
                <span className="skillTreeIcon isFolder" aria-hidden="true">
                  {isOpen ? <FolderOpen size={14} /> : <Folder size={14} />}
                </span>
              </>
            ) : (
              <>
                <span className="skillTreeSpacer" aria-hidden="true" />
                <span className="skillTreeIcon" aria-hidden="true">
                  <FileIcon path={node.key} />
                </span>
              </>
            )}
            <span className="skillTreeLabel">{node.title}</span>
          </button>
          {!node.isLeaf && isOpen && node.children && renderNodes(node.children, depth + 1)}
        </div>
      );
    });
  }

  return (
    <div className="skillFileBrowser">
      <Splitter>
        <Splitter.Panel defaultSize={224} min={168} max="38%">
          <nav className="skillDirectory" aria-label="Skill 文件目录">
            {renderNodes(tree)}
          </nav>
        </Splitter.Panel>
        <Splitter.Panel min={260}>
          <div className="skillFileViewer">
            <div className="skillFileBar">
              <span className="skillFilePath" title={selected}>
                <FileIcon path={selected} />
                <span>{selected}</span>
              </span>
              {isMarkdown && !isImage && (
                <Segmented
                  size="small"
                  aria-label="查看模式"
                  value={viewMode}
                  options={[
                    { label: '预览', value: 'preview' },
                    { label: '源码', value: 'source' },
                  ]}
                  onChange={(value) => setViewMode(value as 'preview' | 'source')}
                />
              )}
              {!isImage && (
                <Button
                  type="text"
                  size="small"
                  aria-label="复制文件内容"
                  icon={copied ? <Check size={14} /> : <Copy size={14} />}
                  disabled={content === null || content === undefined}
                  onClick={handleCopy}
                />
              )}
            </div>

            <div className="skillFileContent" key={`${selected}:${isMarkdown ? viewMode : 'raw'}`}>
              {issue ? (
                <div className="skillFileState" role="alert">
                  <p>读取失败：{issue}</p>
                  <Button
                    onClick={() => {
                      setResult(null);
                      setRevision((value) => value + 1);
                    }}
                  >
                    重试
                  </Button>
                </div>
              ) : content === null || content === undefined ? (
                <div className="skillFileState" role="status" aria-label="正在读取文件">
                  <Skeleton active paragraph={{ rows: 5 }} />
                </div>
              ) : isImage ? (
                <div className="skillImagePreview">
                  <img
                    alt={selected}
                    src={`data:image/${/\.png$/i.test(selected) ? 'png' : /\.webp$/i.test(selected) ? 'webp' : 'jpeg'};base64,${content}`}
                  />
                </div>
              ) : isMarkdown && viewMode === 'preview' ? (
                <SkillMarkdownPreview
                  currentPath={selected}
                  content={content}
                  availablePaths={availablePaths}
                  onOpenLocalPath={(path) => {
                    setSelected(path);
                    setIssue('');
                  }}
                />
              ) : (
                <Suspense
                  fallback={
                    <div className="skillFileState" role="status" aria-label="正在加载代码区域">
                      <Skeleton active paragraph={{ rows: 5 }} />
                    </div>
                  }
                >
                  <SkillCodeViewer
                    path={selected}
                    content={content}
                    scroll={positions.current.get(selected) ?? { top: 0, left: 0 }}
                    onScroll={(position) => positions.current.set(selected, position)}
                  />
                </Suspense>
              )}
            </div>
          </div>
        </Splitter.Panel>
      </Splitter>
    </div>
  );
}
