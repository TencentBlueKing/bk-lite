'use client';

import { Button, Input, Radio } from 'antd';
import type { CanvasEdge } from '../constants/demo-flow';
import type { ConditionGroup, FormFieldSchema } from '../types';
import { ConditionBuilder } from './condition-builder';

interface Props {
  edge: CanvasEdge;
  parallel: boolean;
  index: number;
  total: number;
  fields: string[];
  formFields: FormFieldSchema[];
  fieldTypes: Record<string, string>;
  onChange: (patch: NonNullable<CanvasEdge['data']>) => void;
  onDefault: () => void;
  onCopy: () => void;
  onDelete: () => void;
}

export function BranchEdgeSettings({ edge, parallel, index, total, fields, formFields, fieldTypes, onChange, onDefault, onCopy, onDelete }: Props) {
  const isDefault = Boolean(edge.data?.isDefault);
  return <div className="flex flex-col gap-3">
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-[var(--color-text-2)]">分支名称</span>
      <Input aria-label="分支名称" value={edge.data?.name || ''} placeholder={isDefault ? '其他情况' : `${parallel ? '并行条件' : '分支'}${index + 1}`}
        onChange={event => onChange({ name: event.target.value })} />
    </div>
    <Radio checked={isDefault} onChange={onDefault}>默认分支（其他情况）</Radio>
    <span className="text-xs text-[var(--color-text-3)]">{parallel ? '各条件可同时命中；默认分支在所有条件未命中时执行。' : `优先级 ${index + 1} / ${total}。按顺序匹配，默认分支在所有条件未命中时执行。`}</span>
    {!isDefault ? <>
      <div className="flex flex-col gap-2 border-t border-[var(--color-border)] pt-3">
        <span className="text-xs font-semibold text-[var(--color-text-2)]">满足以下条件时流转</span>
        <ConditionBuilder fields={fields} fieldTypes={fieldTypes} formFields={formFields} value={edge.data?.condition}
          onChange={(condition: ConditionGroup) => onChange({ condition })} />
      </div>
    </> : null}
    <div className="flex gap-2">
      <Button onClick={onCopy}>复制分支</Button>
      <Button danger onClick={onDelete}>删除分支</Button>
    </div>
  </div>;
}
