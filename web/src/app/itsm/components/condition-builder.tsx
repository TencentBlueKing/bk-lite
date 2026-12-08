'use client';

import { CloseOutlined, MinusCircleOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Dropdown, Input, InputNumber, Select } from 'antd';
import type { ConditionGroup, ConditionItem, FormFieldSchema } from '../types';

const OPS = ['=', '!=', '>', '>=', '<', '<=', 'in', 'not_in', 'contains', 'is_empty', 'not_empty'];
const OP_LABELS: Record<string, string> = {
  '=': '等于', '!=': '不等于', '>': '大于', '>=': '大于等于', '<': '小于', '<=': '小于等于',
  in: '属于其中', not_in: '不属于其中', contains: '包含', is_empty: '为空', not_empty: '不为空',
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
  onChange: (value: ConditionGroup) => void;
}

function QuietRemove({ label, className, onClick }: { label: string; className: string; onClick: () => void }) {
  return <button type="button" aria-label={label} onClick={onClick}
    className={`flex h-4 w-4 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-[12px] leading-none text-[var(--color-text-1)] opacity-0 transition-opacity focus-visible:opacity-100 ${className}`}>
    <MinusCircleOutlined />
  </button>;
}

const emptyItem = (field: string): ConditionItem => ({ field, op: '=', value: '' });

export function ConditionBuilder({ fields, fieldTypes = {}, formFields = [], value, compact = false, depth = 0, onChange }: ConditionBuilderProps) {
  const group: ConditionGroup = value && 'logic' in value ? value : { logic: 'and', items: value ? [value] : [emptyItem(fields[0] || '')] };
  const items = group.items;

  const update = (nextItems: ConditionGroup['items'], logic = group.logic) => {
    onChange({ logic, items: nextItems });
  };
  const addCondition = () => update([...items, emptyItem(fields[0] || '')]);
  const addGroup = () => update([...items, { logic: 'and', items: [emptyItem(fields[0] || '')] }]);

  return (
    <div className={!compact
      ? 'flex min-w-0 flex-col gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-fill-1)] p-2.5'
      : `flex min-w-0 flex-col gap-2 rounded-lg border border-[var(--color-border)] p-3 ${depth === 0 ? 'bg-[var(--color-fill-1)]' : depth % 2 === 1 ? 'bg-[var(--color-bg)]' : 'bg-[var(--color-fill-2)]'}`}>
      {compact ? <div className="flex items-center justify-between gap-2">
        <Select size="small" aria-label="条件关系" className="w-32" value={group.logic}
          options={[{ value: 'and', label: '并且 (AND)' }, { value: 'or', label: '或者 (OR)' }]}
          onChange={(logic) => update(items, logic)} />
        <Dropdown trigger={['hover']} mouseEnterDelay={0.15} menu={{ items: [
          { key: 'condition', label: '添加条件', onClick: addCondition },
          { key: 'group', label: '添加条件组', onClick: addGroup },
        ] }}>
          <button type="button" aria-label="添加" className={`flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center rounded border-0 bg-transparent p-0 text-sm text-[var(--color-text-2)] hover:text-[var(--color-text-1)] ${depth > 0 ? 'me-4' : ''}`}>
            <PlusOutlined />
          </button>
        </Dropdown>
      </div> : <div className="flex items-center justify-between gap-2">
        <Select size="small" aria-label="条件关系" className="w-32" value={group.logic}
          options={[{ value: 'and', label: '并且 (AND)' }, { value: 'or', label: '或者 (OR)' }]}
          onChange={(logic) => update(items, logic)} />
      </div>}
      {items.map((item, index) => 'logic' in item ? (
        <div key={index} className={compact ? 'group/set relative' : 'rounded-md border border-[var(--color-border)] p-2'}>
        <div className={compact ? 'min-w-0' : undefined}>
        <ConditionBuilder compact={compact} depth={compact ? depth + 1 : 0} fields={fields} fieldTypes={fieldTypes} formFields={formFields} value={item}
          onChange={next => update(items.map((row, i) => i === index ? next : row))} />
        </div>
        {compact
          ? <QuietRemove label="删除条件组" className="absolute top-1.5 right-1.5 group-hover/set:opacity-100" onClick={() => update(items.filter((_, i) => i !== index))} />
          : <Button size="small" type="text" danger onClick={() => update(items.filter((_, i) => i !== index))}>删除条件组</Button>}
        </div>
      ) : compact ? (
        <div key={`${item.field}-${index}`} className={`group/row relative flex min-w-0 items-center gap-1 ${items.length > 1 ? 'pe-5' : ''}`}>
          <Select aria-label="条件字段" size="small" className="min-w-0 flex-1" popupMatchSelectWidth={false} placeholder="选择字段" value={item.field}
            options={fields.map((field) => ({ label: findField(formFields, field)?.label || field, value: field }))}
            onChange={(field) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, field, op: MULTI_TYPES.has(fieldTypes[field]) ? 'contains' : '=', value: '' } : current))} />
          <Select aria-label="比较方式" size="small" className="w-[88px] shrink-0" popupMatchSelectWidth={false} value={item.op}
            options={opsForType(fieldTypes[item.field]).map((op) => ({ label: OP_LABELS[op], value: op }))}
            onChange={(op) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, op, value: '' } : current))} />
          <div className="min-w-0 flex-1">
            {['is_empty', 'not_empty'].includes(item.op) ? <span className="text-xs text-[var(--color-text-3)]">无需填写</span> : (() => {
              const field = findField(formFields, item.field);
              const options = field?.source?.options;
              if (field && ENUM_TYPES.has(field.type) && options?.length && !field.fetch) return <Select
                aria-label="比较值" size="small" className="w-full" placeholder="选择比较值"
                mode={['in', 'not_in'].includes(item.op) ? 'multiple' : undefined}
                options={options}
                value={item.value === '' ? undefined : item.value as string | number | (string | number)[]}
                onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
              />;
              if (['in', 'not_in'].includes(item.op)) return <Select
                aria-label="比较值" size="small" className="w-full" mode="tags" placeholder="输入后回车添加"
                value={Array.isArray(item.value) ? item.value as (string | number)[] : []}
                onChange={value => update(items.map((current, currentIndex) => currentIndex === index
                  ? { ...current, value: fieldTypes[item.field] === 'number' ? value.map(Number).filter(Number.isFinite) : value }
                  : current))}
              />;
              return fieldTypes[item.field] === 'number' && ['=', '!=', '>', '>=', '<', '<='].includes(item.op) ? <InputNumber
                size="small" className="w-full" placeholder="比较值"
                value={item.value === '' || item.value == null ? null : Number(item.value)}
                onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
              /> : <Input size="small" placeholder="比较值" value={String(item.value ?? '')}
                onChange={(event) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value: event.target.value } : current))} />;
            })()}
          </div>
          {items.length > 1 ? <QuietRemove label="删除条件" className="absolute top-1/2 right-0 -translate-y-1/2 group-hover/row:opacity-100" onClick={() => update(items.filter((_, i) => i !== index))} /> : null}
        </div>
      ) : (
        <div key={`${item.field}-${index}`} className="flex min-w-0 flex-col gap-2 rounded-md border border-[var(--color-border)] bg-[var(--color-bg)] p-2.5">
          <div className="flex min-w-0 items-center gap-1">
            <Select
              aria-label="条件字段"
              size="small"
              className="min-w-0 flex-1"
              popupMatchSelectWidth={false}
              placeholder="选择字段"
              value={item.field}
              options={fields.map((field) => ({ label: findField(formFields, field)?.label || field, value: field }))}
              onChange={(field) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, field, op: MULTI_TYPES.has(fieldTypes[field]) ? 'contains' : '=', value: '' } : current))}
            />
            {items.length > 1 && <Button size="small" type="text" danger aria-label="删除条件" icon={<CloseOutlined />} onClick={() => update(items.filter((_, i) => i !== index))} />}
          </div>
          <div className="grid min-w-0 grid-cols-[minmax(0,120px)_minmax(0,1fr)] items-center gap-2">
            <Select
              aria-label="比较方式"
              size="small"
              className="min-w-0"
              popupMatchSelectWidth={false}
              value={item.op}
              options={opsForType(fieldTypes[item.field]).map((op) => ({ label: OP_LABELS[op], value: op }))}
              onChange={(op) => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, op, value: '' } : current))}
            />
          {['is_empty', 'not_empty'].includes(item.op) ? <span className="text-xs text-[var(--color-text-3)]">无需填写</span> : (() => {
            const field = findField(formFields, item.field);
            const options = field?.source?.options;
            if (field && ENUM_TYPES.has(field.type) && options?.length && !field.fetch) return <Select
              aria-label="比较值" size="small" className="w-full" placeholder="选择比较值"
              mode={['in', 'not_in'].includes(item.op) ? 'multiple' : undefined}
              options={options}
              value={item.value === '' ? undefined : item.value as string | number | (string | number)[]}
              onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
            />;
            if (['in', 'not_in'].includes(item.op)) return <Select
              aria-label="比较值" size="small" className="w-full" mode="tags" placeholder="输入后回车添加"
              value={Array.isArray(item.value) ? item.value as (string | number)[] : []}
              onChange={value => update(items.map((current, currentIndex) => currentIndex === index
                ? { ...current, value: fieldTypes[item.field] === 'number' ? value.map(Number).filter(Number.isFinite) : value }
                : current))}
            />;
            return fieldTypes[item.field] === 'number' && ['=', '!=', '>', '>=', '<', '<='].includes(item.op) ? <InputNumber
            size="small" className="w-full" placeholder="比较值"
            value={item.value === '' || item.value == null ? null : Number(item.value)}
            onChange={value => update(items.map((current, currentIndex) => currentIndex === index ? { ...current, value } : current))}
          /> : <Input
            size="small"
            placeholder="比较值"
            value={String(item.value ?? '')}
            onChange={(event) => update(items.map((current, currentIndex) => (
              currentIndex === index ? { ...current, value: event.target.value } : current
            )))}
          />;
          })()}
          </div>
          {findField(formFields, item.field)?.fetch?.mode === 'options' ? <span className="text-[11px] text-[var(--color-text-3)]">动态选项在设计时不加载，请填写实际值。</span> : null}
        </div>
      ))}
      {compact ? null : <div className="grid grid-cols-2 gap-2">
        <Button size="small" type="dashed" onClick={addCondition}>添加条件</Button>
        <Button size="small" type="dashed" onClick={addGroup}>添加条件组</Button>
      </div>}
    </div>
  );
}
