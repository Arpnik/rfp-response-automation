import { TableKit } from '@tiptap/extension-table';
import { EditorContent, useEditor, useEditorState, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import type { ReactNode } from 'react';

/**
 * The email body as the recipient will see it: paragraphs, lists, and the lane table, all editable.
 * The backend cleans the HTML again before sending, so only email-safe markup goes out.
 */
export function RichEmailEditor({
  initialHtml,
  onChange,
}: {
  initialHtml: string;
  onChange: (html: string) => void;
}) {
  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        heading: { levels: [2, 3] },
        code: false,
        codeBlock: false,
        blockquote: false,
        link: { openOnClick: false, autolink: true },
      }),
      TableKit.configure({ table: { resizable: false } }),
    ],
    content: initialHtml,
    editorProps: { attributes: { class: 'email-body min-h-48 px-4 py-3 focus:outline-none' } },
    onUpdate: ({ editor: e }) => onChange(e.getHTML()),
  });
  return (
    <div className="overflow-hidden rounded-md border border-slate-300 bg-white focus-within:border-sky-500 focus-within:ring-1 focus-within:ring-sky-500">
      {editor && <Toolbar editor={editor} />}
      <div className="max-h-[32rem] overflow-auto">
        <EditorContent editor={editor} />
      </div>
    </div>
  );
}

function Toolbar({ editor }: { editor: Editor }) {
  const st = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive('bold'),
      italic: e.isActive('italic'),
      bullets: e.isActive('bulletList'),
      inTable: e.isActive('table'),
      canUndo: e.can().undo(),
      canRedo: e.can().redo(),
    }),
  });
  const run = (f: (c: ReturnType<Editor['chain']>) => ReturnType<Editor['chain']>) =>
    f(editor.chain().focus()).run();
  return (
    <div className="flex flex-wrap items-center gap-1 border-b border-slate-200 bg-slate-50 px-2 py-1 text-xs">
      <Tool label="Bold" active={st.bold} onClick={() => run((c) => c.toggleBold())}>
        <b>B</b>
      </Tool>
      <Tool label="Italic" active={st.italic} onClick={() => run((c) => c.toggleItalic())}>
        <i>I</i>
      </Tool>
      <Tool label="Bullet list" active={st.bullets} onClick={() => run((c) => c.toggleBulletList())}>
        • List
      </Tool>
      <span className="mx-1 h-4 w-px bg-slate-300" aria-hidden />
      <span className="text-slate-500">Table:</span>
      <Tool label="Add row below" disabled={!st.inTable} onClick={() => run((c) => c.addRowAfter())}>
        + Row
      </Tool>
      <Tool label="Delete row" disabled={!st.inTable} onClick={() => run((c) => c.deleteRow())}>
        − Row
      </Tool>
      <Tool label="Add column right" disabled={!st.inTable} onClick={() => run((c) => c.addColumnAfter())}>
        + Column
      </Tool>
      <Tool label="Delete column" disabled={!st.inTable} onClick={() => run((c) => c.deleteColumn())}>
        − Column
      </Tool>
      <span className="mx-1 h-4 w-px bg-slate-300" aria-hidden />
      <Tool label="Undo" disabled={!st.canUndo} onClick={() => run((c) => c.undo())}>
        ↶
      </Tool>
      <Tool label="Redo" disabled={!st.canRedo} onClick={() => run((c) => c.redo())}>
        ↷
      </Tool>
    </div>
  );
}

function Tool({
  label,
  active,
  disabled,
  onClick,
  children,
}: {
  label: string;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-pressed={active}
      disabled={disabled}
      onMouseDown={(e) => e.preventDefault()} // keep the editor's selection
      onClick={onClick}
      className={`rounded px-1.5 py-0.5 ${active ? 'bg-slate-200 text-slate-900' : 'text-slate-700 hover:bg-slate-200'} disabled:cursor-not-allowed disabled:opacity-40`}
    >
      {children}
    </button>
  );
}
