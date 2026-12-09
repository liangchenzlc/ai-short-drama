import { Button, Popover } from 'antd';
import { FolderOpen, Info, Upload } from 'lucide-react';
import { useState } from 'react';

type SkillImportDropzoneProps = {
  replacing: boolean;
  onSelectFile: () => void;
  onSelectDirectory: () => void;
  onDropFiles: (files: File[]) => void;
};

const formatRules = (
  <div className="skillFormatRules">
    <p>每个 SKILL.md 对应一个独立 Skill 单元，支持单文件、ZIP 包或文件夹批量导入。</p>
    <p>主文件上限 64 KiB，单资源 256 KiB；单单元最多 64 文件 / 1 MiB；集合最多 32 单元 / 512 文件 / 8 MiB。</p>
    <p>代码、HTML 与脚本仅作为只读文本资料保存与预览，不会在宿主机执行。</p>
  </div>
);

export function SkillImportDropzone({
  replacing,
  onSelectFile,
  onSelectDirectory,
  onDropFiles,
}: SkillImportDropzoneProps) {
  const [dragOver, setDragOver] = useState(false);

  return (
    <div
      className={`skillImportDrop${dragOver ? ' isDragOver' : ''}`}
      onDragOver={(event) => {
        event.preventDefault();
        if (!dragOver) setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragOver(false);
        onDropFiles(Array.from(event.dataTransfer.files));
      }}
    >
      <span className="skillImportDropIcon" aria-hidden="true">
        <Upload size={24} />
      </span>
      <p className="skillImportDropTitle">
        {replacing ? '拖入新的 Markdown / ZIP 包以替换当前版本' : '拖入 Markdown / ZIP 文件，或从本地选择'}
      </p>
      <div className="skillImportChoices">
        <Button type="primary" onClick={onSelectFile}>
          选择文件
        </Button>
        <Button icon={<FolderOpen size={16} />} onClick={onSelectDirectory}>
          选择文件夹
        </Button>
      </div>
      <Popover content={formatRules} title="格式与大小要求" trigger="click">
        <button type="button" className="skillFormatTrigger">
          <Info size={14} />
          格式与大小限制
        </button>
      </Popover>
    </div>
  );
}
