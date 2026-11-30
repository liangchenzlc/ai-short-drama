import type { ReactNode } from 'react';
export function AccessiblePageTitle({ id, title }: { id: string; title: string }) {
  return <h1 id={id} className="sr-only">{title}</h1>;
}

export function ListToolbar({ count, hint, actions }: { count: ReactNode; hint?: ReactNode; actions: ReactNode }) {
  return (
    <div className="generation-list-toolbar">
      <p>
        {count}
        {hint && <span>{hint}</span>}
      </p>
      <div className="list-toolbar-actions">{actions}</div>
    </div>
  );
}
