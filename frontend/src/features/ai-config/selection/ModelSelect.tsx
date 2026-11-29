import { useConfigCatalog } from '@host/features/ai-config/catalog/ConfigCatalogProvider';
import { useModelPreferences } from '@host/features/ai-config/preferences/ModelPreferences';
import { ProviderModelPicker } from '@host/features/ai-config/selection/providerModelPicker';
import { resolveConfigSelection } from '@host/features/ai-config/selection/config-selection';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { AiConfig } from '@host/types/ai-config/editor/config-model';
import type { GenerationKind } from '@host/types/generations/api';
import { Alert, Button } from 'antd';
import { useEffect } from 'react';
import { createPortal } from 'react-dom';
export function ConfigSelect({
  kind,
  value,
  onChange,
  onResolvedChange,
  allowDefault = true,
  autoDefault = true,
  disabled = false,
  label = '模型配置',
  preferenceKey,
  optionLayout,
  presentation,
  feedbackContainer,
  filterConfig,
}: {
  kind: GenerationKind;
  value?: string;
  onChange?: (value: string | undefined) => void;
  onResolvedChange?: (value: string | undefined) => void;
  allowDefault?: boolean;
  autoDefault?: boolean;
  disabled?: boolean;
  label?: string;
  preferenceKey?: string;
  optionLayout?: 'single' | 'detailed' | 'compact';
  presentation?: 'standard-creation';
  feedbackContainer?: HTMLElement | null;
  filterConfig?: (item: AiConfig) => boolean;
}) {
  const preferences = useModelPreferences();
  const remember = preferences.enabled && allowDefault && autoDefault;
  const key = preferenceKey ?? `model:${kind}:${label}`;
  const waiting = remember && !preferences.ready;
  const { items: catalog, loading, error, refresh } = useConfigCatalog(kind);
  const items = filterConfig ? catalog.filter(filterConfig) : catalog;
  const selected = resolveConfigSelection(
    items,
    kind,
    value ?? (remember ? preferences.values[key] : undefined),
    allowDefault && autoDefault,
  );
  const usableSelected =
    selected && items.some((item) => item.id === selected && item.enabled && item.serviceType === kind)
      ? selected
      : undefined;
  useEffect(() => {
    if (!loading && !waiting) onResolvedChange?.(usableSelected);
  }, [loading, waiting, onResolvedChange, usableSelected]);
  const compact = optionLayout === 'compact';
  const hasFeedback =
    error || (remember && preferences.error) || (allowDefault && autoDefault && !loading && !selected);
  const feedback = presentation ? (
    <>
      {error && (
        <StudioFeedback
          type="error"
          message={error}
          action={
            <Button size="small" onClick={refresh}>
              重试模型列表
            </Button>
          }
        />
      )}
      {remember && preferences.error && (
        <StudioFeedback type="warning" message={`模型偏好未同步：${preferences.error}`} />
      )}
    </>
  ) : hasFeedback ? (
    <div className="generation-config-feedback">
      {error && (
        <Alert
          type="error"
          showIcon
          message={error}
          action={
            <Button size="small" onClick={refresh}>
              重试
            </Button>
          }
        />
      )}
      {remember && preferences.error && <Alert type="warning" message={`模型偏好未同步：${preferences.error}`} />}
      {allowDefault && autoDefault && !loading && !error && !selected && (
        <Alert
          type="warning"
          showIcon
          message={presentation ? '请先选择一个已启用的模型。' : '尚未设置此类型的默认模型，请先选择一个已启用的模型。'}
        />
      )}
    </div>
  ) : null;
  return (
    <div className="generation-config-select">
      <ProviderModelPicker label={label} value={selected} compact={compact} disabled={disabled || waiting} loading={loading || waiting}
        clear={!compact} placeholder={!allowDefault ? '全部模型配置' : autoDefault ? '请选择模型配置' : '沿用原任务配置'}
        items={items.map(item => ({
          value: item.id, label: item.name, detail: `${item.modelKey}${item.isDefault ? ' · 默认' : ''}${!item.enabled ? ' · 停用' : ''}`,
          providerId: item.connection.id, providerName: item.connection.display_name, disabled: allowDefault && !item.enabled,
        }))} onChange={id => { onChange?.(id); if (remember) void preferences.save(key, id); }} />
      {feedbackContainer ? createPortal(feedback, feedbackContainer) : feedback}
    </div>
  );
}
