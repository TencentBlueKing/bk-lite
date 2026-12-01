'use client';

import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Alert, Button, Input, Select } from 'antd';
import type { DesignNode } from '../constants/demo-flow';
import { useTranslation } from '@/utils/i18n';

export interface WorkflowStageConfig {
  key: string;
  name: string;
  node_ids: string[];
}

interface Props {
  nodes: DesignNode[];
  stages: WorkflowStageConfig[];
  onChange: (stages: WorkflowStageConfig[]) => void;
  disabled?: boolean;
}

export function WorkflowStageEditor({ nodes, stages, onChange, disabled = false }: Props) {
  const { t } = useTranslation();
  const available = nodes.filter(node => !['start', 'end'].includes(node.type));
  const assigned = new Set(stages.flatMap(stage => stage.node_ids));
  const patch = (index: number, values: Partial<WorkflowStageConfig>) => onChange(stages.map((stage, position) => position === index ? { ...stage, ...values } : stage));
  const add = () => {
    let number = 1;
    while (stages.some(stage => stage.key === `stage_${number}`)) number++;
    onChange([...stages, { key: `stage_${number}`, name: t('itsm.design.stageNew'), node_ids: [] }]);
  };
  const move = (index: number, direction: -1 | 1) => {
    const next = [...stages];
    [next[index], next[index + direction]] = [next[index + direction], next[index]];
    onChange(next);
  };

  return <section aria-label={t('itsm.design.stageConfig')} className="h-full overflow-y-auto p-3">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 className="m-0 text-base font-semibold text-[var(--color-text-1)]">{t('itsm.design.stageTitle')}</h2>
        <p className="mb-0 mt-1 text-xs text-[var(--color-text-3)]">{t('itsm.design.stageHint')}</p>
      </div>
      <Button aria-label={t('itsm.design.stageAdd')} icon={<PlusOutlined />} disabled={disabled || available.length === 0 || stages.length >= 20} onClick={add}>{t('itsm.design.stageAdd')}</Button>
    </div>
    {!available.length && <Alert type="info" showIcon message={t('itsm.design.stageNoNodes')} />}
    {stages.map((stage, index) => <div key={stage.key} className="mb-3 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-4">
      <div className="flex flex-wrap items-start gap-3">
        <span className="pt-1 text-sm font-medium text-[var(--color-text-2)]">{index + 1}</span>
        <div className="min-w-[180px] flex-1">
          <label htmlFor={`stage-name-${stage.key}`} className="mb-1 block text-xs text-[var(--color-text-2)]">{t('itsm.design.stageName')} <span className="text-[var(--color-danger)]">*</span></label>
          <Input id={`stage-name-${stage.key}`} aria-label={`${index + 1} ${t('itsm.design.stageName')}`} maxLength={128} showCount value={stage.name} disabled={disabled} onChange={event => patch(index, { name: event.target.value })} />
        </div>
        <div className="min-w-[240px] flex-[2]">
          <label htmlFor={`stage-nodes-${stage.key}`} className="mb-1 block text-xs text-[var(--color-text-2)]">{t('itsm.design.stageNodes')} <span className="text-[var(--color-danger)]">*</span></label>
          <Select id={`stage-nodes-${stage.key}`} aria-label={`${index + 1} ${t('itsm.design.stageNodes')}`} className="w-full" mode="multiple" value={stage.node_ids} disabled={disabled} placeholder={t('itsm.design.stageSelectNodes')} options={available.map(node => ({ value: node.id, label: node.name, disabled: assigned.has(node.id) && !stage.node_ids.includes(node.id) }))} onChange={node_ids => patch(index, { node_ids })} />
        </div>
        <div className="flex gap-1 pt-5">
          <Button type="text" aria-label={`${t('itsm.design.stageMoveUp')} ${index + 1}`} icon={<ArrowUpOutlined />} disabled={disabled || index === 0} onClick={() => move(index, -1)} />
          <Button type="text" aria-label={`${t('itsm.design.stageMoveDown')} ${index + 1}`} icon={<ArrowDownOutlined />} disabled={disabled || index === stages.length - 1} onClick={() => move(index, 1)} />
          <Button type="text" danger aria-label={`${t('itsm.design.stageRemove')} ${index + 1}`} icon={<DeleteOutlined />} disabled={disabled} onClick={() => onChange(stages.filter((_, position) => position !== index))} />
        </div>
      </div>
      {!stage.node_ids.length && <p className="mb-0 mt-2 text-xs text-[var(--color-warning)]">{t('itsm.design.stageRequiredNodes')}</p>}
    </div>)}
  </section>;
}
