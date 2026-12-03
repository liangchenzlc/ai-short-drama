import { ProviderModelPicker } from '@host/features/ai-config/selection/providerModelPicker';
import { AssistantPromptInput, PromptTokenProvider } from '@host/features/assistant/composer/AssistantPromptField';
import { splitHighlightedText } from '@host/features/assistant/composer/prompt-tokens';
import { browseSkillKey, ComposerSuggestions, composerTokenAt, handleSuggestionKey, skillKey, skillSuggestions } from '@host/features/assistant/skills/composerSuggestions';
import { useSkillCandidates } from '@host/features/assistant/skills/useSkillCandidates';
import { settingsPath, skillsPath } from '@host/shared/navigation/paths';
import type { AgentSkill } from '@host/types/assistant/engine';
import type { MediaAsset } from '@host/types/generations/api';
import type { PromptCanvasKind, PromptProjectFields, PromptUploadKind } from '@host/types/projects/management';
import { Alert, Button, Input, type GetRef } from 'antd';
import { ArrowUp, CircleAlert, Check, FileText, FolderOpen, Image, Music2, Plus, Slash, Upload, Video, X } from 'lucide-react';
import { useRef, useState, type ChangeEvent, type KeyboardEvent, type RefObject, type ReactNode } from 'react';
import { documentOrigin, validSeriesCount } from '@host/features/creation/writing/brief/dramaSettings';
import { scriptCharacterCount } from '@host/features/creation/writing/editor/script-selection';
import { confirmAction } from '@host/shared/ui/confirm';
import { DramaEpisodePicker, DramaSourceTabs, DramaTools } from './dramaSettings';
import { HomeToolMenu } from './homeToolMenu';
import { HomeAssetPicker, type HomeMediaKind } from './homeAssetPicker';
import { useHomeModels } from './useHomeModels';
import { homeMaterialAccept, homeMaterialLimit, homeMaterialLimitMessage, homeSourceAccept, useHomeUploads, type HomeFile } from './useHomeUploads';
import type { HomeDraft, LaunchError } from './usePromptLaunch';

const canvasTypes = {
  agent: ['Agent 模式', '描述你想生成的画面，或说清要做什么'],
  image: ['图片生成', '描述画面主体、构图与光线'],
  video: ['视频生成', '描述镜头运动与画面变化'],
  audio: ['音频生成', '描述声音、情绪与时长'],
} as const;
const documentSources = {
  novel: { upload: '载入小说', placeholder: '或粘贴小说原文，TXT 或 Markdown', request: '补充改编要求（可选）' },
  script: { upload: '载入剧本', placeholder: '或粘贴剧本原文，TXT 或 Markdown', request: '补充创作要求（可选）' },
};
const mediaKinds: readonly HomeMediaKind[] = ['image', 'video', 'audio'];
const materialIcons = { image: Image, video: Video, audio: Music2, text: FileText };
type Range = { start: number; end: number };

export function HomeComposer({ draft, input, busy, error, onCheck, onClearError, onChange, onSubmit }: {
  draft: HomeDraft;
  input: RefObject<GetRef<typeof Input.TextArea> | null>;
  busy: boolean;
  error: LaunchError | null;
  onCheck: () => void;
  onClearError: () => void;
  onChange: (patch: Partial<HomeDraft>) => void;
  onSubmit: (fields: PromptProjectFields) => void;
}) {
  const models = useHomeModels(draft.mode, draft.canvasKind);
  const uploads = useHomeUploads();
  const [assetPicker, setAssetPicker] = useState(false);
  const [skillMenu, setSkillMenu] = useState(false);
  const [mention, setMention] = useState<ReturnType<typeof composerTokenAt>>(null);
  const [issue, setIssue] = useState('');
  const [dragging, setDragging] = useState(false);
  const materialsTrigger = useRef<HTMLButtonElement>(null);
  const skillsTrigger = useRef<HTMLButtonElement>(null);
  const filesInput = useRef<HTMLInputElement>(null);
  const lastDocument = useRef<'novel' | 'script' | null>(null);
  const sourceInput = useRef<HTMLInputElement>(null);
  const aliases = useRef(new Map<string, string>());
  const composing = useRef(false);
  const drama = draft.mode === 'standard';
  const source = drama && documentOrigin(draft.settings.origin) ? documentSources[draft.settings.origin] : null;
  const kind = draft.canvasKind;
  const mediaMode = !drama && kind !== 'agent';
  const allowed = mediaMode && kind !== 'video' ? [kind] : mediaKinds;
  const tokens = draft.references.map((item) => item.token);
  const files = uploads.files.filter((item) => !item.source || source);
  const pending = files.some((item) => item.status === 'pending');
  const failed = files.some((item) => item.status === 'failed');
  const countValid = !drama || draft.settings.format === 'single' || validSeriesCount(draft.settings.planned_episode_count);
  const idea = drama && !source ? draft.idea : undefined;
  const hasContent = countValid && (source
    ? !!draft.sourceText.trim() || files.some((item) => item.source && item.status === 'ready')
    : splitHighlightedText(draft.text, tokens).some((part) => !part.token && part.text.trim()));
  const slots = draft.materials.length + uploads.files.length + draft.references.length;
  const slash = mention?.kind === 'skill' ? mention : null;
  const skills = useSkillCandidates(slash?.query ?? '', draft.mode, (!!slash || skillMenu) && !busy);
  const skillItems = skillSuggestions(skills.items);
  const query = mention?.query.toLowerCase() ?? '';
  const candidates = mention?.kind === 'subject' ? [
    ...draft.materials.map((item) => ({ key: `media:${item.id}`, name: item.name, kind: item.kind, preview: item.url,
      target: { media_id: item.id } })),
    ...files.flatMap((item) => !item.source && item.status === 'ready' && item.id && item.kind
      ? [{ key: `upload:${item.id}`, name: item.name, kind: item.kind, preview: item.preview, target: { upload_id: item.id } }]
      : []),
  ].filter((item) => (!mediaMode || allowed.some((value) => value === item.kind)) && item.name.toLowerCase().includes(query)) : [];
  const inlineOptions = slash ? skillItems : candidates.map((item) => {
    const Icon = materialIcons[item.kind];
    return { value: item.key, label: <span className="homeMentionName" title={item.name}>{item.name}</span>,
      icon: item.kind === 'image' && item.preview ? <img className="homeMentionThumb" src={item.preview} alt="" /> : <Icon size={15} aria-hidden /> };
  });
  const canSuggest = !busy && !assetPicker && !skills.loading && !skills.error;
  const inlineOpen = !!mention && !skillMenu && canSuggest && inlineOptions.length > 0;
  const skillMenuOpen = skillMenu && canSuggest;
  const modelLabel = { text: '文本模型', image: '图片模型', video: '视频模型', audio: '音频模型' }[models.type];
  const noModels = !models.loading && !models.error && !models.id;
  const modelURL = `${settingsPath}/models?type=${models.type}`;

  function nameFor(key: string, name: string) {
    const known = aliases.current.get(key);
    if (known) return known;
    const base = name.replace(/[\r\n]+/g, ' ').trim().slice(0, 255) || '未命名素材';
    const used = new Set(aliases.current.values());
    let alias = base;
    for (let index = 2; used.has(alias); index++) alias = `${base} (${index})`;
    aliases.current.set(key, alias);
    return alias;
  }

  function addFiles(incoming: FileList, asSource = false) {
    if (busy) return false;
    onClearError();
    const full = uploads.add(Array.from(incoming), asSource, slots, nameFor);
    setIssue(full ? homeMaterialLimitMessage : '');
    return full;
  }

  function updateText(text: string, references = draft.references, patch?: Partial<HomeDraft>) {
    const active = new Set(splitHighlightedText(text, references.map((item) => item.token)).filter((part) => part.token).map((part) => part.text));
    onChange({ ...patch, text, references: references.filter((item) => active.has(item.token)) });
    setIssue('');
  }

  function updateMention(value: string, caret: number, inserted?: string | null) {
    const next = composerTokenAt(value, caret, true);
    const continuing = next && next.kind === mention?.kind && next.start === mention.start;
    setMention(next && (continuing || inserted === value[next.start]) ? next : null);
  }

  function changeText(event: ChangeEvent<HTMLTextAreaElement>) {
    const { value, selectionStart: caret } = event.currentTarget;
    const native = event.nativeEvent as InputEvent;
    updateText(value);
    if (!busy && !composing.current && !native.isComposing) {
      updateMention(value, caret, native.inputType === 'insertText' ? native.data : null);
    }
  }

  function restoreCaret(caret: number) {
    requestAnimationFrame(() => {
      const area = input.current?.resizableTextArea?.textArea;
      area?.focus({ preventScroll: true });
      area?.setSelectionRange(caret, caret);
    });
  }

  function closeAssetPicker() {
    setAssetPicker(false);
    requestAnimationFrame(() => materialsTrigger.current?.focus({ preventScroll: true }));
  }

  function pickAssets(assets: MediaAsset[]) {
    const picked = assets.flatMap((asset) => asset.media_type === 'document' || draft.materials.some((item) => item.id === asset.media_id)
      ? [] : [{ id: asset.media_id, name: nameFor(`media:${asset.media_id}`, asset.name), kind: asset.media_type, url: asset.url }]);
    onChange({ materials: [...draft.materials, ...picked] });
    closeAssetPicker();
  }

  function selectInline(key: string) {
    if (!mention) return;
    if (slash) { selectSkill(key, slash); return; }
    const item = candidates.find((candidate) => candidate.key === key) ?? candidates[0];
    if (!item) return;
    const token = `@${item.name}`;
    const known = draft.references.some((entry) => entry.token === token);
    if (!known && slots >= homeMaterialLimit) {
      setIssue(homeMaterialLimitMessage);
      setMention(null);
      return;
    }
    const inserted = `${token} `;
    updateText(draft.text.slice(0, mention.start) + inserted + draft.text.slice(mention.end),
      known ? draft.references : [...draft.references, { ...item.target, token, kind: item.kind }]);
    setMention(null);
    restoreCaret(mention.start + inserted.length);
  }

  function selectSkill(key: string, range?: Range) {
    if (key === browseSkillKey) {
      window.open(skillsPath, '_blank', 'noopener,noreferrer');
    } else {
      const skill = skills.items.find((item) => skillKey(item) === key);
      if (!skill) return;
      applySkill(skill, range);
    }
    setMention(null);
    setSkillMenu(false);
    if (range) restoreCaret(key === browseSkillKey ? range.end : range.start);
    else skillsTrigger.current?.focus({ preventScroll: true });
  }

  function applySkill({ id, name, content_version }: AgentSkill, range?: Range) {
    const skill = { id, name, content_version };
    if (range) updateText(draft.text.slice(0, range.start) + draft.text.slice(range.end), undefined, { skill });
    else onChange({ skill });
  }

  function send(readyOnly = false) {
    if (busy || pending || slash || inlineOpen || assetPicker || skillMenu) return;
    if (models.error) { models.retry(); return; }
    if (noModels) { window.open(modelURL, '_blank', 'noopener,noreferrer'); return; }
    if (!models.id || models.loading || !hasContent) return;
    if (failed && !readyOnly) { setIssue('有文件未发送'); return; }
    const ready = files.filter((item): item is HomeFile & { id: string; kind: PromptUploadKind } => item.status === 'ready' && !!item.id && !!item.kind);
    if (mediaMode) {
      const wrong = [
        ...draft.materials, ...ready, ...draft.references.map((item) => ({ name: item.token, kind: item.kind })),
      ].find((item) => !allowed.some((value) => value === item.kind));
      if (wrong) { setIssue(`「${wrong.name}」不适用于当前创作类型`); return; }
    }
    setIssue('');
    onSubmit({
      workspace_mode: draft.mode,
      ...(drama ? { settings: { ...draft.settings, planned_episode_count: draft.settings.format === 'single' ? 1 : draft.settings.planned_episode_count! },
        format_explicit: !!draft.formatExplicit, count_explicit: !!draft.countExplicit }
        : { canvas_kind: kind }),
      prompt: draft.text,
      ...(source || idea ? { source_text: source ? draft.sourceText : idea } : {}),
      model_config_id: models.id,
      ...(draft.skill ? { skill: { id: draft.skill.id, content_version: draft.skill.content_version } } : {}),
      media_attachment_ids: draft.materials.map((item) => item.id),
      media_references: draft.references.map(({ kind: _kind, ...reference }) => reference),
      upload_ids: ready.filter((item) => !item.source).map((item) => item.id),
      source_upload_ids: ready.filter((item) => item.source).map((item) => item.id),
    });
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>, navigateSuggestions: (event: KeyboardEvent) => void) {
    if (busy || composing.current || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
    if (mention && handleSuggestionKey(event, inlineOpen, navigateSuggestions, () => setMention(null))) return;
    if (event.key === 'Enter' && !event.shiftKey && (!source || event.ctrlKey || event.metaKey) && !slash) {
      event.preventDefault();
      send();
    }
  }

  const fileTag = (file: HomeFile) => <DraftTag key={file.key} name={file.name} kind={file.kind} preview={file.preview}
    error={file.error} pending={file.status === 'pending'} busy={busy} onRemove={() => {
      uploads.remove(file.key); setIssue(''); onClearError();
    }} />;
  const settings = { value: draft.settings, disabled: busy, onChange: async (patch: Partial<HomeDraft['settings']>) => {
    if (patch.origin && documentOrigin(patch.origin)) {
      if (lastDocument.current && lastDocument.current !== patch.origin && (draft.sourceText.trim() || uploads.files.some(file => file.source)) &&
        !(await confirmAction('切换创作方式后，使用已载入的原文？', { title: '沿用原文', confirmText: '使用这份原文' }))) return;
      lastDocument.current = patch.origin;
    }
    setIssue(''); onChange({ settings: { ...draft.settings, ...patch },
      ...(patch.format !== undefined ? { formatExplicit: true, countExplicit: false }
        : patch.planned_episode_count !== undefined ? { countExplicit: true } : {}) });
  } };

  return <>
    <div className={`homeComposerCard${dragging && !busy ? ' isDragging' : ''}`} aria-busy={busy} data-testid="homeComposer"
      onDragOver={(event) => { if (event.dataTransfer.types.includes('Files')) {
        event.preventDefault(); event.dataTransfer.dropEffect = busy ? 'none' : 'copy'; setDragging(!busy);
      } }}
      onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
      onDrop={(event) => { if (event.dataTransfer.files.length) {
        event.preventDefault(); setDragging(false);
        addFiles(event.dataTransfer.files, !!source && (event.target as HTMLElement).closest('.homeSourceDrop') !== null);
      } }}>
      {drama && <DramaSourceTabs {...settings} />}
      <div className="homeComposerBody">
        {drama && !source && !idea && draft.text.trim() && !draft.references.length && (
          <Button type="text" size="small" className="homeIdeaSuggestion" disabled={busy} onClick={() => {
            const prompt = '把这个想法写成故事梗概。';
            updateText(prompt, [], { idea: draft.text });
            restoreCaret(prompt.length);
          }}>把这个想法写成故事梗概</Button>
        )}
        {idea && <div className="homeIdeaSuggestion"><DraftTag busy={busy} name="故事想法" onRemove={() => {
          const text = draft.text === '把这个想法写成故事梗概。' ? idea : `${idea}\n\n${draft.text}`;
          updateText(text, undefined, { idea: undefined });
          restoreCaret(text.length);
        }} /></div>}
        {(draft.skill || draft.materials.length > 0 || files.some((item) => !item.source)) && <div className="homeDraftTags" aria-label="已添加的技能和素材">
          {draft.materials.map((item) => <DraftTag key={item.id} name={item.name} kind={item.kind} preview={item.url} busy={busy}
            onRemove={() => { onChange({ materials: draft.materials.filter((material) => material.id !== item.id) }); setIssue(''); }} />)}
          {files.filter((item) => !item.source).map(fileTag)}
          {draft.skill && <DraftTag icon={<Slash size={13} />} name={draft.skill.name ?? '技能'} busy={busy} onRemove={() => onChange({ skill: null })} />}
        </div>}
        {source && <div className="homeSourceDrop" onClick={(event) => {
          if (!busy && event.target === event.currentTarget) sourceInput.current?.click();
        }} onPaste={(event) => {
          if (event.clipboardData.files.length) { event.preventDefault(); addFiles(event.clipboardData.files, true); }
        }}>
          <Button type="text" className="homeSourceUpload" disabled={busy} icon={<Upload size={16} />}
            onClick={() => sourceInput.current?.click()}>{source.upload}</Button>
          <Input.TextArea aria-label="创作原文" className="homePromptInput" variant="borderless" disabled={busy}
            autoSize={{ minRows: 2, maxRows: 5 }} maxLength={131072} value={draft.sourceText} placeholder={source.placeholder}
            onChange={(event) => { onChange({ sourceText: event.currentTarget.value }); setIssue(''); }} />
          <span className="homeSourceCount">已载入 {(scriptCharacterCount(draft.sourceText) + files.reduce((total, file) => total + (file.source ? file.characters ?? 0 : 0), 0)).toLocaleString()} 字</span>
        </div>}
        {source && files.some((item) => item.source) && <div className="homeDraftTags" aria-label="原文文件">{files.filter((item) => item.source).map(fileTag)}</div>}
        <ComposerSuggestions block={false} open={inlineOpen} items={inlineOptions} rootClassName="homeSuggestionMenu"
          onOpenChange={(open) => { if (!open) setMention(null); }} onSelect={selectInline}>
          {({ onKeyDown }) => <PromptTokenProvider tokens={tokens}>
            <AssistantPromptInput ref={input} aria-label={source ? '创作要求' : '创作提示词'} className="homePromptInput" variant="borderless"
              value={draft.text} disabled={busy} maxLength={source ? 31900 : 32000} autoSize={{ minRows: 2, maxRows: 7 }}
              placeholder={source ? source.request : drama ? '一句话说清你想拍什么' : canvasTypes[kind][1]}
              onChange={changeText} onKeyDown={(event) => keyDown(event, onKeyDown)} onBlur={() => setMention(null)}
              onCompositionStart={() => { composing.current = true; }} onCompositionEnd={(event) => {
                composing.current = false;
                updateMention(event.currentTarget.value, event.currentTarget.selectionStart);
              }}
              onPaste={(event) => { if (event.clipboardData.files.length) { event.preventDefault(); addFiles(event.clipboardData.files); } }} />
          </PromptTokenProvider>}
        </ComposerSuggestions>
        {(slash || skillMenu) && skills.error && <span className="homeSkillError" role="status">{skills.error}</span>}
        <input ref={filesInput} type="file" multiple hidden accept={homeMaterialAccept} onChange={(event) => {
          if (event.target.files?.length) addFiles(event.target.files);
          event.target.value = '';
        }} />
        <input ref={sourceInput} type="file" multiple hidden accept={homeSourceAccept} onChange={(event) => {
          if (event.target.files?.length) addFiles(event.target.files, true);
          event.target.value = '';
        }} />
        <div className="homeComposerToolbar" aria-label="创作工具" role="group">
          <div className="homeComposerTools">
            {drama ? <DramaTools {...settings} /> : <HomeToolMenu label={`创作类型：${canvasTypes[kind][0]}`} value={kind} disabled={busy}
              options={Object.entries(canvasTypes).map(([key, [label]]) => ({ key, label: <span className="homeMenuOption">{label}{key === kind && <Check size={14} aria-hidden />}</span> }))}
              onChoose={(next) => { setIssue(''); onChange({ canvasKind: next as PromptCanvasKind }); }}>{canvasTypes[kind][0]}</HomeToolMenu>}
            <HomeToolMenu label="素材" triggerRef={materialsTrigger} disabled={busy} icon={<Plus size={16} />}
              options={[{ key: 'local', label: '本地上传', icon: <Upload size={15} /> }, { key: 'assets', label: '从资产库选择', icon: <FolderOpen size={15} /> }]}
              onChoose={(key) => { if (key === 'local') filesInput.current?.click(); else setAssetPicker(true); }}>素材</HomeToolMenu>
            <ComposerSuggestions block={false} open={skillMenuOpen} items={skillItems} rootClassName="homeSuggestionMenu"
              onOpenChange={(open) => { if (!open) setSkillMenu(false); }} onSelect={selectSkill}>
              {({ onKeyDown }) => <Button type="text" ref={skillsTrigger} className="homeTool" disabled={busy} icon={<Slash size={14} />}
                aria-haspopup="menu" aria-expanded={skillMenuOpen} onBlur={() => setSkillMenu(false)}
                onClick={() => { setMention(null); setSkillMenu(!skillMenu); }} onKeyDown={(event) => {
                  if (skillMenu && handleSuggestionKey(event, skillMenuOpen, onKeyDown, () => setSkillMenu(false))) return;
                  if (event.key === 'ArrowDown') { event.preventDefault(); setSkillMenu(true); }
                }}>技能</Button>}
            </ComposerSuggestions>
            {drama && <DramaEpisodePicker {...settings} />}
          </div>
          <div className="homeComposerActions">
            {noModels ? <Button type="text" className="homeTool" disabled={busy} href={busy ? undefined : modelURL} target="_blank" rel="noopener noreferrer">去配置模型</Button>
              : models.error ? <Button type="text" className="homeTool" disabled={busy} onClick={models.retry}>重新读取模型</Button>
              : <ProviderModelPicker quiet compact className="homeModelPicker" items={models.items.map((item) => ({
                value: item.id, label: item.name, detail: item.model_key, providerId: item.connection_id, providerName: item.connection_name,
              }))} value={models.id} onChange={(id) => { if (id) models.onChange(id); onClearError(); }} label={modelLabel}
                placeholder={modelLabel} loading={models.loading && !models.id} disabled={busy || !models.id} />}
            <Button type="primary" className="homeSend" aria-label="发送" title={!source ? 'Enter 发送 · Shift + Enter 换行' : 'Ctrl + Enter 发送'}
              loading={busy} disabled={busy || pending || (!noModels && !models.error && (!hasContent || models.loading))} icon={<ArrowUp size={18} />} onClick={() => send()} />
          </div>
        </div>
      </div>
    </div>
    {(error || issue || models.error) && <Alert className="homeSubmitIssue" type="error" message={error?.message || issue || models.error} action={<>
      {error?.action === 'check' && <Button size="small" disabled={busy} onClick={onCheck}>核对结果</Button>}
      {error?.action === 'models' && !noModels && <Button size="small" type="link" href={busy ? undefined : modelURL} disabled={busy}
        target="_blank" rel="noopener noreferrer">去配置模型</Button>}
      {issue === '有文件未发送' && failed && <Button size="small" disabled={busy || pending} onClick={() => send(true)}>仅发送已就绪项</Button>}
    </>} />}
    {assetPicker && !busy && <HomeAssetPicker kinds={mediaKinds} remaining={homeMaterialLimit - slots}
      existingIds={new Set(draft.materials.map((item) => item.id))}
      accept={homeMaterialAccept} onUpload={addFiles} onConfirm={pickAssets} onClose={closeAssetPicker} />}
  </>;
}

function DraftTag({ icon, kind = 'text', name, preview, busy, error, pending, onRemove }: {
  icon?: ReactNode; kind?: PromptUploadKind; name: string; preview?: string | null; busy: boolean; error?: string;
  pending?: boolean; onRemove: () => void;
}) {
  const Icon = materialIcons[kind];
  return <span className={`homeDraftTag${error ? ' isFailed' : ''}`} aria-busy={pending}>
    {error ? <CircleAlert size={13} aria-hidden /> : icon ?? (kind === 'image' && preview ? <img src={preview} alt="" /> : <Icon size={13} aria-hidden />)}
    <span className="homeDraftTagName" title={name}>{name}</span>
    {error && <span className="homeDraftTagStatus" role="status">未发送 · {error}</span>}
    {pending && <span className="homeDraftTagStatus" role="status">上传中</span>}
    <Button size="small" type="text" icon={<X size={13} />} aria-label={`移除 ${name}`} disabled={busy} onClick={onRemove} />
  </span>;
}
