import type { ReactNode } from 'react';
import type { LlmModel } from '@/app/opspilot/types/skill';

interface ModelOptionLike {
  name: string;
  vendor_name?: string | null;
}

export const isSelectableLlmModel = (model: LlmModel) =>
  model.enabled !== false && model.vendor_enabled !== false;

export interface BoundModelHint {
  id: number;
  name?: string;
  vendor_name?: string | null;
  available?: boolean | null;
}

const boundModelId = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isInteger(value) && value > 0) {
    return value;
  }
  if (typeof value === 'string' && /^[1-9]\d*$/.test(value)) {
    return Number(value);
  }
  return null;
};

export const getModelOptionText = (model: ModelOptionLike, unavailableMark?: string): string => {
  const base = model.vendor_name ? `${model.name} (${model.vendor_name})` : model.name;
  return unavailableMark ? `${base}（${unavailableMark}）` : base;
};

export const renderModelOptionLabel = (model: ModelOptionLike, unavailableMark?: string): ReactNode => {
  return (
    <>
      <span>{model.name}</span>
      {model.vendor_name ? <span style={{ color: 'var(--color-text-3)' }}> ({model.vendor_name})</span> : null}
      {unavailableMark ? <span style={{ color: 'var(--color-text-3)' }}>（{unavailableMark}）</span> : null}
    </>
  );
};

export const filterModelOption = (input: string, option?: { title?: string | number | null }): boolean => {
  return String(option?.title || '').toLowerCase().includes(input.toLowerCase());
};

const modelOption = (model: ModelOptionLike & { id: number }, disabled: boolean, mark?: string) => ({
  value: model.id,
  disabled,
  title: getModelOptionText(model, mark),
  label: renderModelOptionLabel(model, mark),
});

// 列表决定可选范围。已绑定模型的名称和启停状态可由详情提供，不能从列表缺失推断停用。
export const getLlmModelOptions = (
  models: readonly LlmModel[] | null | undefined,
  current: unknown,
  t: (key: string, fallback: string) => string,
  hints: readonly BoundModelHint[] = [],
) => {
  const options = (models ?? []).filter(isSelectableLlmModel).map((model) => modelOption(model, false));
  const present = new Set(options.map((option) => option.value));
  for (const value of Array.isArray(current) ? current : [current]) {
    const id = boundModelId(value);
    if (id == null || present.has(id)) continue;
    present.add(id);
    const row = models?.find((item) => item.id === id);
    const hint = hints.find((item) => item.id === id);
    const model = row ?? { id, name: hint?.name?.trim() || String(id), vendor_name: hint?.vendor_name };
    let mark: string | undefined;
    if (row || hint?.available === false) {
      mark = t('modelOption.disabled', '已停用');
    } else if (models === null) {
      mark = t('modelOption.loadFailed', '模型列表加载失败');
    }
    options.push(modelOption(model, true, mark));
  }
  return options;
};
