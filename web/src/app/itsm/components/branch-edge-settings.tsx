import { Input, Switch, Tooltip } from 'antd';
import type { CanvasEdge } from '../constants/demo-flow';
import type { ConditionGroup, FormFieldSchema } from '../types';
import { ConditionBuilder } from './condition-builder';
import { FieldTip } from './field-row';
import { useTranslation } from '@/utils/i18n';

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
  const { t } = useTranslation();
  const isDefault = Boolean(edge.data?.isDefault);
  const onlyExit = isDefault && total < 2;
  const toggle = <Switch aria-label={t('itsm.branch.default')} checked={isDefault} disabled={onlyExit} onChange={checked => { if (checked) onDefault(); else onClearDefault(); }} />;
  return <div className="flex flex-col gap-4">
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-[var(--color-text-2)]">{t('itsm.branch.name')}</span>
      <Input aria-label={t('itsm.branch.name')} value={edge.data?.name || ''} placeholder={isDefault ? t('itsm.branch.other') : `${t(parallel ? 'itsm.branch.parallelCondition' : 'itsm.branch.branch')}${index + 1}`}
        onChange={event => onChange({ name: event.target.value })} />
    </div>
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-[var(--color-text-2)]">{t('itsm.branch.default')}</span>
      {onlyExit ? <Tooltip title={t('itsm.branch.onlyExit')}><span className="inline-flex w-fit">{toggle}</span></Tooltip> : <span className="inline-flex w-fit">{toggle}</span>}
      {handoff && !isDefault ? <span role="status" className="text-xs text-[var(--color-text-3)]">{handoff}</span> : null}
    </div>
    <div className="flex flex-col gap-2">
      <span className="inline-flex items-center text-xs font-medium text-[var(--color-text-2)]">
        {t('itsm.branch.condition')}
        {isDefault ? <FieldTip tip={t('itsm.branch.otherHint')} /> : parallel ? <FieldTip tip={t('itsm.branch.parallelHint')} /> : null}
      </span>
      {isDefault ? null : <>
        <ConditionBuilder compact fields={fields} fieldTypes={fieldTypes} formFields={formFields} value={edge.data?.condition}
          onChange={(condition: ConditionGroup) => onChange({ condition })} />
      </>}
    </div>
  </div>;
}
