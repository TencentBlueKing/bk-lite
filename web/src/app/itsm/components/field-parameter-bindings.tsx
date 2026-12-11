'use client';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Input, InputNumber, Select } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { FormFieldSchema } from '../types';
import { FieldTip } from './field-row';

export interface ParameterSchema { properties?: Record<string, { type?: string; title?: string; description?: string; default?: unknown; enum?: (string | number)[] }>; required?: string[] }

export function FieldParameterBindings({ value, fields, onChange, schema, columns, tableLayout = false, sameRow = false, hideAdd = false }: { sameRow?: boolean; tableLayout?: boolean; hideAdd?: boolean; schema?: ParameterSchema; columns?: { key: string; type: string }[]; value: Record<string, unknown>; fields: FormFieldSchema[]; onChange: (value: Record<string, unknown>) => void }) {
  const { t } = useTranslation();
  const options = fields.flatMap(function flatten(field): { value: string; label: string }[] { return field.state === 'hidden' ? [] : [{ value: field.key, label: `${field.label} (${field.key})` }, ...(field.children || []).flatMap(flatten)]; });
  const entries = Object.entries({ ...Object.fromEntries(Object.keys(schema?.properties || {}).map(key => [key, schema?.properties?.[key].default])), ...value });
  const showDescription = entries.some(([key]) => Boolean(schema?.properties?.[key]?.description));
  const valueHelp = [
    `${t('itsm.bindings.fixedValue')}\n${t('itsm.bindings.fixedHelp')}`,
    `${sameRow ? t('itsm.bindings.sameRowField') : t('itsm.bindings.formField')}\n${sameRow ? t('itsm.bindings.sameRowHelp') : t('itsm.bindings.formHelp')}`,
    `${t('itsm.bindings.userOrTeam')}\n${t('itsm.bindings.userHelp')}`,
    `${t('itsm.bindings.searchOrPage')}\n${t('itsm.bindings.queryHelp')}`,
  ].join('\n\n');
  const grid = showDescription
    ? 'md:grid-cols-[minmax(88px,0.8fr)_48px_72px_minmax(72px,1fr)_minmax(280px,2.6fr)]'
    : 'md:grid-cols-[minmax(88px,0.8fr)_48px_72px_minmax(280px,2.6fr)]';
  return <div className="flex flex-col">
    {tableLayout && <div className={`hidden grid-cols-1 gap-3 border-b border-[var(--color-border)] bg-[var(--color-fill-1)] py-2 pl-3 pr-6 text-sm font-medium text-[var(--color-text-2)] md:grid ${grid}`}>
      <span>{t('itsm.bindings.parameter')}</span>
      <span>{t('itsm.bindings.required')}</span>
      <span>{t('itsm.bindings.type')}</span>
      {showDescription && <span>{t('itsm.bindings.description')}</span>}
      <span className="inline-flex items-center">{t('itsm.bindings.value')}<FieldTip tip={valueHelp} width={420} /></span>
    </div>}
    <div className={tableLayout ? '' : 'flex flex-col gap-2'}>
    {entries.map(([key, item], index) => {
      const definition: NonNullable<ParameterSchema['properties']>[string] | undefined = schema?.properties?.[key] || columns?.find(column => column.key === key);
      const rename = (name: string) => { if (name && name !== key && !(name in value)) onChange(Object.fromEntries(Object.entries(value).map(([k, v]) => [k === key ? name : k, v]))); };
      const match = typeof item === 'string' ? item.match(/^\$\{(form|user|query)\.([^}]*)\}$/) : null;
      const kind = match?.[1] || 'constant';
      const set = (next: unknown) => onChange({ ...value, [key]: next });
      const help = kind === 'form' && sameRow ? t('itsm.bindings.sameRowHelp') : kind === 'form' ? t('itsm.bindings.formHelp') : kind === 'user' ? t('itsm.bindings.userHelp') : kind === 'query' ? t('itsm.bindings.queryHelp') : t('itsm.bindings.fixedHelp');
      const valueLabel = t('itsm.bindings.fixedValueLabel', undefined, { index: index + 1 });
      const clear = () => onChange(Object.fromEntries(Object.entries(value).filter(([k]) => k !== key)));
      const clearButton = schema
        ? <Button type="text" size="small" className="shrink-0 px-1" disabled={schema.required?.includes(key)} aria-label={t('itsm.bindings.resetParameter', undefined, { index: index + 1 })} onClick={clear}>{t('itsm.bindings.reset')}</Button>
        : <Button type="text" size="small" className="shrink-0 !text-[var(--color-text-3)] hover:!text-[var(--color-fail)]" icon={<DeleteOutlined />} aria-label={t('itsm.bindings.deleteParameter', undefined, { index: index + 1 })} onClick={clear} />;
      const constant = definition?.enum
        ? <Select className="w-full" aria-label={valueLabel} value={item as string | number} options={definition.enum.map(v => ({ value: v, label: String(v) }))} onChange={set} />
        : ['integer', 'number'].includes(definition?.type || '')
          ? <InputNumber className="!w-full" aria-label={valueLabel} value={item as number} precision={definition?.type === 'integer' ? 0 : undefined} onChange={set} />
          : definition?.type === 'boolean'
            ? <Select className="w-full" aria-label={valueLabel} value={item == null ? undefined : String(item)} options={[{ value: 'true', label: t('itsm.bindings.yes') }, { value: 'false', label: t('itsm.bindings.no') }]} onChange={v => set(v === 'true')} />
            : <Input aria-label={valueLabel} value={typeof item === 'string' ? item : JSON.stringify(item)} onChange={e => { try { set(definition?.type === 'string' ? e.target.value : JSON.parse(e.target.value)); } catch { set(e.target.value); } }} />;
      const linked = <Select className="w-full" aria-label={t('itsm.bindings.linkedField', undefined, { index: index + 1 })} showSearch optionFilterProp="label" placeholder={t('itsm.bindings.searchAndSelect')} value={match?.[2] || undefined} options={kind === 'form' ? options : kind === 'user' ? [{ value: 'username', label: t('itsm.bindings.currentUser') }, { value: 'teams', label: t('itsm.bindings.currentTeam') }, { value: 'domain', label: t('itsm.bindings.currentDomain') }] : [{ value: 'keyword', label: t('itsm.bindings.keyword') }, { value: 'page', label: t('itsm.bindings.page') }, { value: 'page_size', label: t('itsm.bindings.pageSize') }]} onChange={name => set('${' + kind + '.' + name + '}')} />;
      const editor = <div className="flex min-w-0 items-center gap-2">
        <Select className="w-40 shrink-0" aria-label={t('itsm.bindings.valueSource', undefined, { index: index + 1 })} value={kind} options={[{ value: 'constant', label: t('itsm.bindings.fixedValue') }, { value: 'form', label: sameRow ? t('itsm.bindings.sameRowField') : t('itsm.bindings.formField') }, { value: 'user', label: t('itsm.bindings.userOrTeam') }, { value: 'query', label: t('itsm.bindings.searchOrPage') }]} onChange={next => set(next === 'constant' ? '' : '${' + next + '.' + (({ form: options[0]?.value || '', user: 'username', query: 'keyword' } as Record<string, string>)[next]) + '}')} />
        <div className="min-w-0 flex-1">{kind === 'constant' ? constant : linked}</div>
        {tableLayout ? null : <FieldTip tip={help} width={420} />}
        {tableLayout ? clearButton : null}
      </div>;
      return <div key={key} className={tableLayout ? `grid grid-cols-1 items-center gap-3 border-b border-[var(--color-border)] py-2 pl-3 pr-6 md:grid ${grid}` : 'flex flex-col gap-2 rounded border border-[var(--color-border)] p-2'}>
        <div className="flex min-w-0 items-center gap-1">
          {schema ? <span className="min-w-0 flex-1 truncate text-sm" title={key}>{key}{!tableLayout && ` · ${definition?.type || t('itsm.bindings.unknownParameter')}`}{!tableLayout && schema.required?.includes(key) && <span className="text-[var(--color-fail)]"> *</span>}</span>
          : columns ? <Select className="min-w-0 flex-1" aria-label={t('itsm.bindings.parameterName', undefined, { index: index + 1 })} showSearch optionFilterProp="label" value={key} options={columns.map(column => ({ value: column.key, label: column.key }))} onChange={rename} />
          : <Input aria-label={t('itsm.bindings.parameterName', undefined, { index: index + 1 })} defaultValue={key} placeholder={t('itsm.bindings.parameterNamePlaceholder')} onBlur={e => rename(e.target.value.trim())} />}
          {!tableLayout ? clearButton : null}
        </div>
        {tableLayout && <>
          <span className="text-sm">{schema?.required?.includes(key) ? t('itsm.bindings.yes') : t('itsm.bindings.no')}</span>
          <span className="text-sm">{definition?.type || '—'}</span>
          {showDescription && <span className="truncate text-sm text-[var(--color-text-3)]" title={definition?.description || undefined}>{definition?.description || '—'}</span>}
        </>}
        {!tableLayout && definition?.description && <span className="text-sm text-[var(--color-text-3)]">{definition.description}</span>}
        {editor}
      </div>;
    })}
    </div>
    {!schema && !hideAdd && <Button className="mt-2 self-start" size="small" icon={<PlusOutlined />} aria-label={columns ? t('itsm.bindings.addFilter') : t('itsm.bindings.addParameter')} disabled={!!columns && columns.every(column => column.key in value)} onClick={() => { if (columns) { const next = columns.find(column => !(column.key in value)); if (next) onChange({ ...value, [next.key]: '' }); return; } let n = 1; while (`param_${n}` in value) n++; onChange({ ...value, [`param_${n}`]: '' }); }}>{columns ? t('itsm.bindings.addFilter') : t('itsm.bindings.addParameter')}</Button>}
  </div>;
}
