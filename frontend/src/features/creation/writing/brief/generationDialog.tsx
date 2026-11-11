import { Dialog } from '@host/shared/ui/Dialog';
import type { DemoGenerationTarget, DemoOrigin } from '@host/types/creation/writing/writingDemo';
import { Button, Checkbox, Select } from 'antd';
import { useState } from 'react';
import './brief.css';

export function GenerationDialog({ series, origin, onSubmit, onClose }: {
  series: boolean;
  origin: DemoOrigin | null;
  onSubmit: (targets: DemoGenerationTarget[]) => void;
  onClose: () => void;
}) {
  const options: { id: DemoGenerationTarget; label: string; disabled?: boolean }[] = [
    { id: 'synopsis', label: '故事梗概' },
    { id: 'outline', label: series ? '剧本大纲' : '故事大纲', disabled: origin === 'outline' },
    { id: 'subjects', label: '主体设定' },
    { id: 'script', label: '剧本正文', disabled: origin === 'script' },
  ];
  const [targets, setTargets] = useState<DemoGenerationTarget[]>(options.filter((item) => !item.disabled && item.id !== 'script').map((item) => item.id));
  const generating = targets.length > 0;

  return <Dialog title="生成剧本创作" className="wbGenerationDialog writingSetupGeneration" onClose={onClose}>
    <div className="wbDialogBody">
      <div className="writingGenerationField"><span>生成内容</span>
        <div className="wbTargets" role="group" aria-label="生成内容">
          {options.map((target) => <Checkbox key={target.id} checked={targets.includes(target.id)} disabled={target.disabled}
            onChange={({ target: { checked } }) => setTargets((previous) => checked ? [...previous, target.id] : previous.filter((id) => id !== target.id))}>
            {target.label}
          </Checkbox>)}
        </div>
      </div>
      <div className="wbModelRow"><span className="wbModelLabel">文本模型</span>
        <Select aria-label="文本模型" disabled={!generating} value="demo" options={[{ value: 'demo', label: '演示文本模型' }]} />
      </div>
    </div>
    <footer className="wbDialogFoot"><Button onClick={onClose}>取消</Button>
      <Button type="primary" onClick={() => onSubmit(targets)}>{generating ? '开始生成' : '开始写'}</Button>
    </footer>
  </Dialog>;
}
