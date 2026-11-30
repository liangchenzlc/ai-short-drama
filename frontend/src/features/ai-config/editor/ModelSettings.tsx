import { ExportModelBundle } from '@host/features/ai-config/bundles/exportModelBundle';
import { ImportModelBundle } from '@host/features/ai-config/bundles/importModelBundle';
import { aiModelConfigs } from '@host/features/ai-config/editor/config-api';
import { modelKinds } from '@host/features/ai-config/editor/config-model';
import { ConfigureModels } from '@host/features/ai-config/editor/configureModels';
import { ModelCards } from '@host/features/ai-config/editor/modelCards';
import { useModelSettings } from '@host/features/ai-config/editor/useModelSettings';
import { ModelConfigTest } from '@host/features/ai-config/testing/ModelConfigTest';
import { Dialog } from '@host/shared/ui/Dialog';
import type { ServiceType } from '@host/types/ai-config/editor/config-model';
import { Alert, Button, ConfigProvider, Skeleton, type ThemeConfig } from 'antd';
import { Download, Plus, Upload } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import './modelSettings.css';

const labels = { text: '文本', image: '图片', video: '视频', audio: '音频' };

const selection = { colorPrimary: '#15803d', colorPrimaryHover: '#167d47', colorPrimaryBorder: '#4ade80' };
const modelControlTheme: ThemeConfig = { components: { Checkbox: selection, Radio: selection } };

export function ModelSettings({ serviceType, returnTo }: { serviceType: ServiceType; returnTo: string | null }) {
  const [counts, setCounts] = useState<Partial<Record<ServiceType, number>>>({});
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void aiModelConfigs.counts(controller.signal).then(setCounts).catch(() => {});
    return () => controller.abort();
  }, [revision]);
  return <div className="modelSettings">
    <ConfigProvider theme={modelControlTheme}>
      <ActiveModels key={serviceType} kind={serviceType} counts={counts} returnTo={returnTo}
        onChanged={() => setRevision(value => value + 1)} />
    </ConfigProvider>
  </div>;
}

function ActiveModels({ kind, counts, returnTo, onChanged }: {
  kind: ServiceType; counts: Partial<Record<ServiceType, number>>; returnTo: string | null; onChanged: () => void;
}) {
  const models = useModelSettings(kind);
  const [bundle, setBundle] = useState<'import' | 'export' | null>(null);
  const reload = () => { models.reload(); onChanged(); };
  const link = (type: ServiceType) => `/settings/models?${new URLSearchParams({ type, ...(returnTo ? { return_to: returnTo } : {}) })}`;
  return <>
    <header className="modelSettingsHeader">
      <h2 className="sr-only">模型配置</h2>
      <nav className="modelTabs" aria-label="模型类型">
        {modelKinds.map(type => <Link key={type} to={link(type)} aria-current={kind === type ? 'page' : undefined}>
          {labels[type]} <span>{type === kind && !models.loading ? models.total : counts[type] ?? 0}</span>
        </Link>)}
      </nav>
      <div className="modelSettingsActions">
        <Button icon={<Upload size={15} />} onClick={() => setBundle('import')}>导入配置</Button>
        <Button icon={<Download size={15} />} onClick={() => setBundle('export')}>导出配置</Button>
        <Button type="primary" icon={<Plus size={16} />} onClick={models.add}>配置模型</Button>
      </div>
    </header>
    {models.loading && <div className="modelCardLoading" aria-busy="true"><Skeleton active paragraph={{ rows: 2 }} /><Skeleton active paragraph={{ rows: 2 }} /></div>}
    {!models.loading && models.error && <Alert showIcon type="error" message={models.error} action={<Button size="small" onClick={reload}>重试</Button>} />}
    {!models.loading && !models.error && (models.items.length ? <>
      <ModelCards items={models.items} kind={kind} busyId={models.busyId} onEdit={models.edit} onAdd={models.addToConnection} onDelete={models.confirmDelete}
        onDefault={models.setDefault} onTest={models.setTesting} onEnabled={models.toggleEnabled} />
      {models.items.length < models.total && <div className="modelMore"><Button loading={models.loadingMore} onClick={() => void models.loadMore()}>加载更多</Button></div>}
    </> : <div className="modelEmpty"><h3>还没有{labels[kind]}模型</h3></div>)}
    {models.form && <ConfigureModels kind={kind} {...models.form} onClose={models.closeForm} onSaved={() => { models.closeForm(); reload(); }} />}
    {models.deleting && <Dialog title="删除模型" onClose={() => models.setDeleting(null)} canClose={!models.busyId}>
      <p>删除「{models.deleting.name}」后不能再发起新任务；供应商连接、其他模型和历史记录保留。{models.deleting.isDefault && '此模型的默认项将清除。'}</p>
      {models.deleteError && <p role="alert" className="form-error">{models.deleteError}</p>}
      <div className="dialog-actions"><Button onClick={() => models.setDeleting(null)} disabled={!!models.busyId}>取消</Button>
        {models.deleteConflict ? <Button onClick={() => { models.setDeleting(null); reload(); }}>重新加载列表</Button>
          : <Button danger type="primary" loading={!!models.busyId} onClick={() => void models.remove().then(onChanged)}>删除</Button>}
      </div>
    </Dialog>}
    {models.testing && <ModelConfigTest config={models.testing} onClose={() => models.setTesting(null)} />}
    {bundle === 'export' && <ExportModelBundle onClose={() => setBundle(null)} />}
    {bundle === 'import' && <ImportModelBundle onClose={() => setBundle(null)} onImported={() => { setBundle(null); reload(); }} />}
  </>;
}
