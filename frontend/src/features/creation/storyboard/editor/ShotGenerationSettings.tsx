import type { ReactNode } from 'react';
export function ShotGenerationSettings({
  active,
  children,
  id,
}: {
  active: boolean;
  children: ReactNode;
  id?: string;
}) {
  return (
    <div id={id} className="standard-object-settings" hidden={!active} aria-label="分镜生成设置">
      <div className="shot-settings-scroll">{children}</div>
    </div>
  );
}
