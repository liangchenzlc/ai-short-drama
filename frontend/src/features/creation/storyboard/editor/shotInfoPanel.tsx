import type { ShotRead } from '@host/types/creation/storyboard/shots';
import { Button } from 'antd';
import { Image } from 'lucide-react';
import type { ReactNode } from 'react';

export function ShotInfoPanel({ shot, information, onImage }: { shot: ShotRead; information: ReactNode; onImage: () => void }) {
  return <aside className="shotInfoPanel" aria-label="镜头资料">
    <header className="workbenchInfoHeader">
      <h3>镜头资料</h3>
      <Button type="text" aria-haspopup="dialog" icon={<Image size={16} />} onClick={onImage}>
        分镜图{shot.image?.url && <img src={shot.image.url} alt="" />}
      </Button>
    </header>
    {information}
  </aside>;
}
