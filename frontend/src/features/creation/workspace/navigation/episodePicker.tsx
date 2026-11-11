import type { DemoEpisode } from '@host/types/creation/writing/writingDemo';
import { Dropdown } from 'antd';
import { ChevronDown } from 'lucide-react';

/** 集级阶段共用的当前集选择器；资产阶段不显示。 */
export function EpisodePicker({
  episodes,
  current,
  onChange,
}: {
  episodes: DemoEpisode[];
  current: number;
  onChange: (episode: number) => void;
}) {
  const items = episodes.map((episode, index) => {
    const title = episode.title.trim();
    return {
      key: String(index + 1),
      label: `第 ${String(index + 1).padStart(2, '0')} 集${title ? ` · ${title}` : ''}`,
    };
  });
  return (
    <Dropdown
      trigger={['click']}
      menu={{
        items,
        selectedKeys: [String(current)],
        style: { maxHeight: 320, overflowY: 'auto' },
        onClick: ({ key }) => onChange(Number(key)),
      }}
    >
      <button type="button" className="creation-episode-picker" aria-label="切换当前集">
        <span>第 {String(current).padStart(2, '0')} 集</span>
        <ChevronDown size={12} aria-hidden="true" />
      </button>
    </Dropdown>
  );
}
