import { json } from '@codemirror/lang-json';
import { markdown } from '@codemirror/lang-markdown';
import { yaml } from '@codemirror/lang-yaml';
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language';
import { EditorView } from '@codemirror/view';
import { tags } from '@lezer/highlight';
import CodeMirror from '@uiw/react-codemirror';
import { useMemo } from 'react';

type SkillCodeViewerProps = {
  path: string;
  content: string;
  scroll: { top: number; left: number };
  onScroll: (value: { top: number; left: number }) => void;
};

const darkTheme = EditorView.theme(
  {
    '&': {
      height: '100%',
      backgroundColor: '#141414',
      color: 'var(--ink)',
      fontSize: '13px',
    },
    '&.cm-focused': {
      outline: 'none',
    },
    '.cm-scroller': {
      fontFamily: "'JetBrains Mono', 'Cascadia Code', 'Fira Code', Consolas, monospace",
      lineHeight: '1.75',
      overflow: 'auto',
    },
    '.cm-content': {
      padding: '16px 0',
      minHeight: '100%',
    },
    '.cm-gutters': {
      backgroundColor: '#121212',
      color: '#63636c',
      borderRight: '1px solid var(--hair)',
      paddingRight: '4px',
    },
    '.cm-lineNumbers .cm-gutterElement': {
      paddingLeft: '14px',
      paddingRight: '10px',
      minWidth: '42px',
      fontVariantNumeric: 'tabular-nums',
      fontSize: '12px',
    },
    '.cm-line': {
      paddingLeft: '16px',
      paddingRight: '22px',
    },
    '.cm-selectionBackground, &.cm-focused .cm-selectionBackground, ::selection': {
      backgroundColor: 'rgba(148, 163, 184, 0.22) !important',
    },
  },
  { dark: true },
);

const darkHighlight = HighlightStyle.define([
  { tag: [tags.heading1, tags.heading2, tags.heading3, tags.heading], color: '#93c5fd', fontWeight: '600' },
  { tag: tags.strong, color: '#fde68a', fontWeight: '600' },
  { tag: tags.emphasis, color: '#e4e4e7', fontStyle: 'italic' },
  { tag: [tags.keyword, tags.propertyName, tags.attributeName], color: '#93c5fd' },
  { tag: [tags.string, tags.special(tags.string)], color: '#86efac' },
  { tag: [tags.number, tags.bool, tags.atom, tags.null], color: '#fdba74' },
  { tag: [tags.comment, tags.meta, tags.processingInstruction, tags.contentSeparator], color: '#71717a' },
  { tag: [tags.link, tags.url], color: '#67e8f9', textDecoration: 'underline' },
  { tag: [tags.monospace, tags.quote], color: '#c4b5fd' },
  { tag: [tags.list, tags.punctuation, tags.separator, tags.bracket], color: '#71717a' },
]);

export default function SkillCodeViewer({ path, content, scroll, onScroll }: SkillCodeViewerProps) {
  const extensions = useMemo(
    () => [
      darkTheme,
      syntaxHighlighting(darkHighlight),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({
        tabindex: '0',
        role: 'textbox',
        'aria-readonly': 'true',
        'aria-multiline': 'true',
        'aria-label': `只读文件 ${path}`,
      }),
      ...(/\.md$/i.test(path)
        ? [markdown()]
        : /\.jsonl?$/i.test(path)
          ? [json()]
          : /\.ya?ml$/i.test(path)
            ? [yaml()]
            : []),
    ],
    [path],
  );

  return (
    <CodeMirror
      value={content}
      height="100%"
      readOnly
      editable={false}
      indentWithTab={false}
      extensions={extensions}
      theme="none"
      basicSetup={{
        lineNumbers: true,
        foldGutter: false,
        highlightActiveLine: false,
        highlightActiveLineGutter: false,
        autocompletion: false,
        history: false,
        closeBrackets: false,
        bracketMatching: false,
        highlightSelectionMatches: false,
      }}
      onCreateEditor={(view) => {
        view.requestMeasure({
          read: () => scroll,
          write: (position) => {
            view.scrollDOM.scrollTop = position.top;
            view.scrollDOM.scrollLeft = position.left;
          },
        });
        view.scrollDOM.addEventListener('scroll', () =>
          onScroll({
            top: view.scrollDOM.scrollTop,
            left: view.scrollDOM.scrollLeft,
          }),
        );
      }}
    />
  );
}
