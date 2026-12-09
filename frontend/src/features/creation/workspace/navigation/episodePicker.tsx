import type { EpisodeSummary } from '@host/types/creation/writing/episodes';
import { Dropdown } from 'antd';
import { ChevronDown } from 'lucide-react';
import { useState } from 'react';

/** 集级阶段共用的当前集选择器；资产阶段不显示。 */
export function EpisodePicker({
  episodes,
  current,
  onChange,
}: {
  episodes: EpisodeSummary[];
  current?: string;
  onChange: (episode: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const items = episodes.map((episode) => {
    const title = episode.title.trim();
    return {
      key: episode.id,
      label: `第 ${String(episode.position).padStart(2, '0')} 集${title ? ` · ${title}` : ''}`,
    };
  });
  return (
    <Dropdown
      trigger={['click']}
      open={open}
      onOpenChange={setOpen}
      autoFocus
      menu={{
        items,
        selectedKeys: current ? [current] : [],
        style: { maxHeight: 320, overflowY: 'auto' },
        onClick: ({ key }) => onChange(key),
      }}
    >
      <button type="button" className="creation-episode-picker" aria-label="切换当前集" aria-haspopup="menu" aria-expanded={open}>
        <span>{episodes.find((item) => item.id === current) ? `第 ${String(episodes.find((item) => item.id === current)!.position).padStart(2, '0')} 集` : '选择剧集'}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
    </Dropdown>
  );
}
