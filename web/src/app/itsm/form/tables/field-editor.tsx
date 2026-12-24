'use client';
import { PlusOutlined } from '@ant-design/icons';
import { Button, Input, Select } from 'antd';
import { FieldTip } from '@/app/itsm/components/field-row';
import { useTranslation } from '@/utils/i18n';
export interface TableField { key: string; label: string; type: string }
export interface FieldRowError { label?: string; key?: string }

export function FieldEditor({ fields, fixedKeys, onChange, errors = [] }: {fields: TableField[]; fixedKeys: string[]; errors?: FieldRowError[]; onChange: (fields: TableField[]) => void}) {
  const { t } = useTranslation();
  const fieldTypes = [
    { value: 'string', label: t('itsm.form.tables.typeText') }, { value: 'number', label: t('itsm.form.tables.typeNumber') },
    { value: 'boolean', label: t('itsm.form.tables.typeBoolean') }, { value: 'date', label: t('itsm.form.tables.typeDate') },
    { value: 'datetime', label: t('itsm.form.tables.typeDateTime') }, { value: 'object', label: t('itsm.form.tables.typeJsonObject') },
    { value: 'array', label: t('itsm.form.tables.typeJsonArray') },
  ];
  const update = (index: number, value: Partial<TableField>) => onChange(fields.map((f,i) => i===index ? {...f,...value} : f));
  return <div className="flex flex-col gap-3">
    <div className="flex min-h-8 items-center justify-between gap-3">
      <span className="text-sm leading-5 text-[var(--color-text-2)]">{t('itsm.form.tables.fields')}</span>
      <Button type="text" size="small" className="shrink-0 px-1" icon={<PlusOutlined />} aria-label={t('itsm.form.tables.addField')} onClick={() => onChange([...fields, { key: '', label: '', type: 'string' }])}>{t('itsm.form.tables.addField')}</Button>
    </div>
    <div className="grid grid-cols-[1fr_1fr_130px_60px] gap-2 text-xs text-[var(--color-text-3)]">
      <span>{t('itsm.form.tables.fieldName')}</span>
      <span className="inline-flex items-center">{t('itsm.form.tables.fieldKey')}<FieldTip tip={t('itsm.form.tables.fieldKeyHint')} /></span>
      <span>{t('itsm.form.tables.fieldType')}</span><span />
    </div>
    {fields.map((f,i) => <div key={i} className="grid grid-cols-[1fr_1fr_130px_60px] gap-x-2 gap-y-1">
      <Input aria-label={t('itsm.form.tables.fieldNameNumbered', undefined, { index: i+1 })} status={errors[i]?.label ? 'error' : undefined} value={f.label} onChange={e=>update(i,{label:e.target.value})} placeholder={t('itsm.form.tables.fieldLabelExample')} />
      <Input aria-label={t('itsm.form.tables.fieldKeyNumbered', undefined, { index: i+1 })} status={errors[i]?.key ? 'error' : undefined} disabled={fixedKeys.includes(f.key)} value={f.key} onChange={e=>update(i,{key:e.target.value})} placeholder="name" />
      <Select aria-label={t('itsm.form.tables.fieldTypeNumbered', undefined, { index: i+1 })} value={f.type} options={fieldTypes} onChange={type=>update(i,{type})} />
      <Button danger type="text" disabled={fixedKeys.includes(f.key)} onClick={()=>onChange(fields.filter((_,n)=>n!==i))}>{t('itsm.form.tables.removeField')}</Button>
      {errors[i]?.label ? <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{errors[i].label}</p> : <span />}
      {errors[i]?.key ? <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{errors[i].key}</p> : <span />}
    </div>)}
  </div>;
}
