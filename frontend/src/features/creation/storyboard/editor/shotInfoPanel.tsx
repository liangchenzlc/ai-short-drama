import type { ShotRead } from '@host/types/creation/storyboard/shots';
import { Button, Tooltip } from 'antd';
import { Image, PanelRightClose, PanelRightOpen } from 'lucide-react';
import { useEffect, useId, useState, type ReactNode } from 'react';

export function ShotInfoPanel({ shot, information, onImage }: {
  shot: ShotRead;
  information: ReactNode;
  onImage: () => void;
}) {
  const contentId = useId();
  const [collapsed, setCollapsed] = useState(() => innerWidth < 1440);
  useEffect(() => {
    const media = matchMedia('(min-width: 1440px)');
    const change = () => setCollapsed(!media.matches);
    media.addEventListener('change', change);
    return () => media.removeEventListener('change', change);
  }, []);
  const label = collapsed ? '展开镜头资料' : '收起镜头资料';
  return (
    <aside className={'shotInfoPanel' + (collapsed ? ' isCollapsed' : '')} aria-label="镜头资料">
      <header className="shotInfoHeader">
        {!collapsed && <h3>镜头资料</h3>}
        <Tooltip title={label} placement="left"><Button type="text" aria-label={label} aria-expanded={!collapsed}
          aria-controls={contentId} icon={collapsed ? <PanelRightOpen size={17} /> : <PanelRightClose size={17} />}
          onClick={() => setCollapsed((value) => !value)} /></Tooltip>
      </header>
      <div className="shotInfoContent" id={contentId} hidden={collapsed}>
        {information}
        <button type="button" className="shotImageEntry" onClick={onImage}>
          {shot.image?.url ? <img src={shot.image.url} alt="当前分镜图" /> : <span><Image size={22} strokeWidth={1.4} /></span>}
          <span>分镜图<small>{shot.image ? '查看图片' : '尚未生成'}</small></span>
        </button>
      </div>
    </aside>
  );
}
