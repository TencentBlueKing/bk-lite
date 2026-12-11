'use client';

import { CloseOutlined, MinusCircleOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Dropdown, Input, InputNumber, Select } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { ConditionGroup, ConditionItem, FormFieldSchema } from '../types';

const OPS = ['=', '!=', '>', '>=', '<', '<=', 'in', 'not_in', 'contains', 'is_empty', 'not_empty'];
const OP_LABEL_KEYS: Record<string, string> = {
  '=': 'equals', '!=': 'notEquals', '>': 'greater', '>=': 'greaterOrEqual', '<': 'less', '<=': 'lessOrEqual',
  in: 'in', not_in: 'notIn', contains: 'contains', is_empty: 'isEmpty', not_empty: 'notEmpty',
};
const ORDER_OPS = ['>', '>=', '<', '<='];
const MULTI_TYPES = new Set(['multiselect', 'checkbox', 'multiCascade']);
const ENUM_TYPES = new Set(['select', 'multiselect', 'radio', 'checkbox', 'cascade', 'multiCascade']);
const findField = (fields: FormFieldSchema[], key: string): FormFieldSchema | undefined => {
  for (const field of fields) {
    if (field.key === key) return field;
    const nested = findField(field.children || [], key);
    if (nested) return nested;
  }
  return undefined;
};
const opsForType = (type?: string) => MULTI_TYPES.has(type || '')
  ? ['contains', 'is_empty', 'not_empty']
  : type === 'number' || type === 'date' || type === 'datetime'
    ? OPS.filter(op => op !== 'contains')
    : OPS.filter(op => !ORDER_OPS.includes(op));

interface ConditionBuilderProps {
  fields: string[];
  fieldTypes?: Record<string, string>;
  formFields?: FormFieldSchema[];
  value?: ConditionGroup | ConditionItem;
  compact?: boolean;
  depth?: number;
  onRemove?: () => void;
  onChange: (value: ConditionGroup) => void;
}

function QuietRemove({ label, className, onClick }: { label: string; className: string; onClick: () => void }) {
  return <button type="button" aria-label={label} onClick={onClick}
    className={`flex h-4 w-4 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-[12px] leading-none text-[var(--color-text-1)] opacity-0 transition-opacity focus-visible:opacity-100 ${className}`}>
    <MinusCircleOutlined />
  </button>;
}

const emptyItem = (field: string): ConditionItem => ({ field, op: '=', value: '' });

export function ConditionBuilder({ fields, fieldTypes = {}, formFields = [], value, compact = false, depth = 0, onRemove, onChange }: ConditionBuilderProps) {
  const { t } = useTranslation();
  const group: ConditionGroup = value && 'logic' in value ? value : { logic: 'and', items: value ? [value] : [emptyItem(fields[0] || '')] };
  const items = group.items;

  const update = (nextItems: ConditionGroup['items'], logic = group.logic) => {
    onChange({ logic, items: nextItems });
  };
  const addCondition = () => update([...items, emptyItem(fields[0] || '')]);
  const addGroup = () => update([...items, { logic: 'and', items: [emptyItem(fields[0] || '')] }]);

  const surface = `relative flex min-w-0 flex-col gap-3 rounded-lg p-3 ${depth % 2 === 0 ? 'bg-[var(--color-fill-1)]' : 'bg-[var(--color-bg)]'}`;
  const addMenu = (
    <Dropdown trigger={['click']} menu={{ items: [
      { key: 'condition', label: t("itsm.condition.addCondition"), onClick: addCondition },
      { key: 'group', label: t("itsm.condition.addGroup"), onClick: addGroup },
    ] }}>
      <Button size="small" type="text" className="px-1" aria-label={t("itsm.condition.add")}>{t("itsm.condition.add")}</Button>
    </Dropdown>
  );
  return (
    <div className={surface}>
      {onRemove && !compact ? <button type="button" aria-label={t("itsm.condition.removeGroup")} onClick={onRemove}
        className="absolute top-4 right-2 flex h-4 w-4 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-xs leading-none text-[var(--color-text-3)] hover:text-[var(--color-text-1)]">
        <CloseOutlined />
      </button> : null}
      {compact ? <div className="flex items-center justify-between gap-2">
        <Select size="small" aria-label={t("itsm.condition.logic")} className="w-32" value={group.logic}
          options={[{ value: 'and', label: t("itsm.condition.and") }, { value: 'or', label: t("itsm.condition.or") }]}
          onChange={(logic) => update(items, logic)} />
        <Dropdown trigger={['hover']} mouseEnterDelay={0.15} menu={{ items: [
          { key: 'condition', label: t("itsm.condition.addCondition"), onClick: addCondition },
          { key: 'group', label: t("itsm.condition.addGroup"), onClick: addGroup },
        ] }}>
          <button type="button" aria-label={t("itsm.condition.add")} className="flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center rounded border-0 bg-transparent p-0 text-sm text-[var(--color-text-2)] hover:text-[var(--color-text-1)]">
            <PlusOutlined />
          </button>
        </Dropdown>
      </div> : <div className={`flex flex-wrap items-center justify-between gap-2 ${onRemove ? 'pe-6' : ''}`}>
        <Select size="small" aria-label={t("itsm.condition.logic")} className="w-32" value={group.logic}
          options={[{ value: 'and', label: t("itsm.condition.and") }, { value: 'or', label: t("itsm.condition.or") }]}
          onChange={(logic) => update(items, logic)} />
        {addMenu}
      </div>}
      {items.map((item, index) => 'logic' in item ? (
        <div key={index} className={compact ? 'group/set relative' : 'min-w-0'}>
        <ConditionBuilder compact={compact} depth={depth + 1} fields={fields} fieldTypes={fieldTypes} formFields={formFields} value={item}
          onRemove={compact ? undefined : () => update(items.filter((_, i) => i !== index))}
          onChange={next => update(items.map((row, i) => i === index ? next : row))} />
        {compact ? <QuietRemove label={t("itsm.condition.removeGroup")} className="absolute top-0 right-0 z-10 !h-5 !w-5 translate-x-1/2 -translate-y-1/2 !text-sm group-hover/set:opacity-100" onClick={() => update(items.filter((_, i) => i !== index))} /> : null}
        </div>
      ) : compact ? (
        <div key={`${item.field}-${index}`} className={`group/row relative flex min-w-0 items-center gap-1 ${items.length > 1 ? 'pe-5' : ''}`}>
          <Select aria-label={t("itsm.condition.field")} size="small" className="min-w-0 flex-1" popupMatchSelectWidth={false} placeholder={t("itsm.condition.selectField")} value={item.field}
            options={fields.map((field) => ({ label: findField(formFields, field)?.label || field, value: field }))}
            onChange={(field) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, field, op: MULTI_TYPES.has(fieldTypes[field]) ? 'contains' : '=', value: '' } : current))} />
          <Select aria-label={t("itsm.condition.comparison")} size="small" className="w-[88px] shrink-0" popupMatchSelectWidth={false} value={item.op}
            options={opsForType(fieldTypes[item.field]).map((op) => ({ label: t(`itsm.condition.${OP_LABEL_KEYS[op]}`), value: op }))}
            onChange={(op) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, op, value: '' } : current))} />
          <div className="min-w-0 flex-1">
            {['is_empty', 'not_empty'].includes(item.op) ? <span className="text-xs text-[var(--color-text-3)]">{t("itsm.condition.noValue")}</span> : (() => {
              const field = findField(formFields, item.field);
              const options = field?.source?.options;
              if (field && ENUM_TYPES.has(field.type) && options?.length && !field.fetch) return <Select
                aria-label={t("itsm.condition.value")} size="small" className="w-full" placeholder={t("itsm.condition.selectValue")}
                mode={['in', 'not_in'].includes(item.op) ? 'multiple' : undefined}
                options={options}
                value={item.value === '' ? undefined : item.value as string | number | (string | number)[]}
                onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
              />;
              if (['in', 'not_in'].includes(item.op)) return <Select
                aria-label={t("itsm.condition.value")} size="small" className="w-full" mode="tags" placeholder={t("itsm.condition.enterToAdd")}
                value={Array.isArray(item.value) ? item.value as (string | number)[] : []}
                onChange={value => update(items.map((current, currentIndex) => currentIndex === index
                  ? { ...current, value: fieldTypes[item.field] === 'number' ? value.map(Number).filter(Number.isFinite) : value }
                  : current))}
              />;
              return fieldTypes[item.field] === 'number' && ['=', '!=', '>', '>=', '<', '<='].includes(item.op) ? <InputNumber
                size="small" className="w-full" placeholder={t("itsm.condition.value")}
                value={item.value === '' || item.value == null ? null : Number(item.value)}
                onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
              /> : <Input size="small" placeholder={t("itsm.condition.value")} value={String(item.value ?? '')}
                onChange={(event) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value: event.target.value } : current))} />;
            })()}
          </div>
          {items.length > 1 ? <QuietRemove label={t("itsm.condition.removeCondition")} className="absolute top-1/2 right-0 -translate-y-1/2 group-hover/row:opacity-100" onClick={() => update(items.filter((_, i) => i !== index))} /> : null}
        </div>
      ) : (
        <div key={`${item.field}-${index}`} className="flex min-w-0 flex-col gap-2">
          <div className="flex min-w-0 items-center gap-1">
            <Select
              aria-label={t("itsm.condition.field")}
              size="small"
              className="min-w-0 flex-1"
              popupMatchSelectWidth={false}
              placeholder={t("itsm.condition.selectField")}
              value={item.field}
              options={fields.map((field) => ({ label: findField(formFields, field)?.label || field, value: field }))}
              onChange={(field) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, field, op: MULTI_TYPES.has(fieldTypes[field]) ? 'contains' : '=', value: '' } : current))}
            />
            {items.length > 1 && <Button size="small" type="text" danger aria-label={t("itsm.condition.removeCondition")} icon={<CloseOutlined />} onClick={() => update(items.filter((_, i) => i !== index))} />}
          </div>
          <div className="grid min-w-0 grid-cols-[minmax(0,120px)_minmax(0,1fr)] items-center gap-2">
            <Select
              aria-label={t("itsm.condition.comparison")}
              size="small"
              className="min-w-0"
              popupMatchSelectWidth={false}
              value={item.op}
              options={opsForType(fieldTypes[item.field]).map((op) => ({ label: t(`itsm.condition.${OP_LABEL_KEYS[op]}`), value: op }))}
              onChange={(op) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, op, value: '' } : current))}
            />
          {['is_empty', 'not_empty'].includes(item.op) ? <span className="text-xs text-[var(--color-text-3)]">{t("itsm.condition.noValue")}</span> : (() => {
            const field = findField(formFields, item.field);
            const options = field?.source?.options;
            if (field && ENUM_TYPES.has(field.type) && options?.length && !field.fetch) return <Select
              aria-label={t("itsm.condition.value")} size="small" className="w-full" placeholder={t("itsm.condition.selectValue")}
              mode={['in', 'not_in'].includes(item.op) ? 'multiple' : undefined}
              options={options}
              value={item.value === '' ? undefined : item.value as string | number | (string | number)[]}
              onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
            />;
            if (['in', 'not_in'].includes(item.op)) return <Select
              aria-label={t("itsm.condition.value")} size="small" className="w-full" mode="tags" placeholder={t("itsm.condition.enterToAdd")}
              value={Array.isArray(item.value) ? item.value as (string | number)[] : []}
              onChange={value => update(items.map((current, currentIndex) => currentIndex === index
                ? { ...current, value: fieldTypes[item.field] === 'number' ? value.map(Number).filter(Number.isFinite) : value }
                : current))}
            />;
            return fieldTypes[item.field] === 'number' && ['=', '!=', '>', '>=', '<', '<='].includes(item.op) ? <InputNumber
            size="small" className="w-full" placeholder={t("itsm.condition.value")}
            value={item.value === '' || item.value == null ? null : Number(item.value)}
            onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
          /> : <Input
            size="small"
            placeholder={t("itsm.condition.value")}
            value={String(item.value ?? '')}
            onChange={(event) => update(items.map((current, currentIndex) => (
              currentIndex === index ? { ...current, value: event.target.value } : current
            )))}
          />;
          })()}
          </div>
          {findField(formFields, item.field)?.fetch?.mode === 'options' ? <span className="text-[11px] text-[var(--color-text-3)]">{t("itsm.condition.dynamicOptionsHint")}</span> : null}
        </div>
      ))}
    </div>
  );
}
