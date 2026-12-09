import { Input, Switch, Tooltip } from 'antd';
import type { CanvasEdge } from '../constants/demo-flow';
import type { ConditionGroup, FormFieldSchema } from '../types';
import { ConditionBuilder } from './condition-builder';
import { FieldTip } from './field-row';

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
  onClearDefault: () => void;
  handoff?: string;
}

export function BranchEdgeSettings({ edge, parallel, index, total, fields, formFields, fieldTypes, onChange, onDefault, onClearDefault, handoff }: Props) {
  const isDefault = Boolean(edge.data?.isDefault);
  const onlyExit = isDefault && total < 2;
  const toggle = <Switch aria-label="默认分支" checked={isDefault} disabled={onlyExit} onChange={checked => { if (checked) onDefault(); else onClearDefault(); }} />;
  return <div className="flex flex-col gap-4">
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-[var(--color-text-2)]">分支名称</span>
      <Input aria-label="分支名称" value={edge.data?.name || ''} placeholder={isDefault ? '其他情况' : `${parallel ? '并行条件' : '分支'}${index + 1}`}
        onChange={event => onChange({ name: event.target.value })} />
    </div>
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-[var(--color-text-2)]">默认分支</span>
      {onlyExit ? <Tooltip title="只有这一条出口，不能取消默认"><span className="inline-flex w-fit">{toggle}</span></Tooltip> : <span className="inline-flex w-fit">{toggle}</span>}
      {handoff && !isDefault ? <span role="status" className="text-xs text-[var(--color-text-3)]">{handoff}</span> : null}
    </div>
    <div className="flex flex-col gap-2">
      <span className="inline-flex items-center text-xs font-medium text-[var(--color-text-2)]">
        条件
        {isDefault ? <FieldTip tip="其他条件都不满足时走这里" /> : parallel ? <FieldTip tip="可与其他条件同时命中。" /> : null}
      </span>
      {isDefault ? null : <>
        <ConditionBuilder compact fields={fields} fieldTypes={fieldTypes} formFields={formFields} value={edge.data?.condition}
          onChange={(condition: ConditionGroup) => onChange({ condition })} />
      </>}
    </div>
  </div>;
}
