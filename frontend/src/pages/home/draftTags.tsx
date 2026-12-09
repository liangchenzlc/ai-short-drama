import { Button } from 'antd';
import { Children, isValidElement, useLayoutEffect, useRef, useState, type ReactNode } from 'react';

export function DraftTags({ label, children }: { label: string; children: ReactNode }) {
  const row = useRef<HTMLDivElement>(null);
  const [limit, setLimit] = useState(Infinity);
  const [expanded, setExpanded] = useState(false);
  const pills = Children.toArray(children).filter(isValidElement);
  const keys = JSON.stringify(pills.map(pill => pill.key));
  useLayoutEffect(() => {
    const el = row.current!;
    const items = Array.from(el.querySelectorAll<HTMLElement>(':scope > [data-folded]'));
    function measure() {
      const gap = parseFloat(getComputedStyle(el).columnGap);
      let line = 1, width = 0, withCounter = 0;
      const counter = el.querySelector<HTMLElement>('.homeTagMore')!.offsetWidth;
      for (const [i, item] of items.entries()) {
        const next = item.offsetWidth;
        if (width && width + gap + next > el.clientWidth) { line++; width = 0; }
        width += (width ? gap : 0) + next;
        if (line > 2) { setLimit(withCounter); return; }
        if (line === 1 || width + gap + counter <= el.clientWidth) withCounter = i + 1;
      }
      setLimit(items.length);
    }
    measure();
    const observer = new ResizeObserver(measure);
    [el, ...items].forEach(item => observer.observe(item));
    return () => observer.disconnect();
  }, [keys]);
  const hidden = expanded ? 0 : Math.max(0, pills.length - limit);
  return <div className="homeDraftTags" ref={row} aria-label={label}>
    {pills.map((pill, i) => <span key={pill.key} data-folded={!expanded && i >= limit}>{pill}</span>)}
    <Button className="homeTagMore" style={!hidden ? { position: 'absolute', visibility: 'hidden' } : undefined}
      aria-label={`展开剩余 ${hidden} 项`} onClick={() => setExpanded(true)}>+{hidden}</Button>
  </div>;
}
