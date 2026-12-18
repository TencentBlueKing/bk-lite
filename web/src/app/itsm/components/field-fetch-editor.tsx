'use client';
import { ItsmModal as Modal } from '@/app/itsm/components/interaction-surfaces';
import { cloneElement, isValidElement, useEffect, useRef, useState, type CSSProperties, type ReactElement, type ReactNode } from 'react';
import { ArrowRightOutlined, CaretRightOutlined, CheckCircleOutlined, CloseOutlined, DeleteOutlined, PlayCircleOutlined, PlusOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { Alert, Button, Checkbox, Input, Select } from 'antd';
import { useItsmApi } from '../api/useItsmApi';
import { SubformOptions } from './subform-options';
import { CASCADE_TYPES } from '../constants/field-catalog';
import { FieldFetchGuide } from './field-fetch-guide';
import { FieldTip } from './field-row';
import { FieldParameterBindings, type ParameterSchema } from './field-parameter-bindings';
import { compatiblePaths, listPath, sampleAt, samplePaths, type SamplePath } from './field-fetch-mapping';
import type { FieldFetchBinding, FormFieldSchema } from '../types';
import { useTranslation } from '@/utils/i18n';
interface Capability { sources: string[]; mode: FieldFetchBinding['mode'] | null; shape: string | null; fill: boolean }
interface Catalog {
  capabilities?: Record<string, Capability>;
  gateways?: { path: string; method: string; name: string; request_schema?: ParameterSchema }[];
  integrations: { id: number; name: string; kind: string; transport?: string; request_schema?: ParameterSchema }[];
  tables: { key: string; name: string; columns?: { key: string; type: string }[] }[];
  dictionaries: { key: string; name: string }[];
}
const FORM_WIDTH = 900;
const GUIDE_WIDTH = 440;
type GuideKind = 'steps' | 'advanced';

function JsonInput({ label, value, onChange }: { label: string; value: Record<string, unknown>; onChange: (value: Record<string, unknown>) => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState(JSON.stringify(value, null, 2));
  const [error, setError] = useState(false);
  const editing = useRef(false);
  useEffect(() => { if (!editing.current) setText(JSON.stringify(value, null, 2)); }, [value]);
  return <label className="flex flex-col gap-2 text-sm">{label}<Input.TextArea aria-label={label} rows={3} value={text} onFocus={() => { editing.current = true; }} onBlur={() => { editing.current = false; }} status={error ? 'error' : undefined} onChange={e => {
    setText(e.target.value);
    try { const next = JSON.parse(e.target.value); if (!next || Array.isArray(next) || typeof next !== 'object') throw Error(); setError(false); onChange(next); } catch { setError(true); }
  }} />{error && <span className="text-[var(--color-fail)]">{t('itsm.fetchEditor.invalidJson')}</span>}</label>;
}

function pathName(path: { value?: string | number; label?: string; type?: string }) {
  const value = path.value == null ? '' : String(path.value);
  if (value) return value;
  const suffix = path.type ? ` · ${path.type}` : '';
  const label = path.label || '';
  return suffix && label.endsWith(suffix) ? label.slice(0, -suffix.length) : label;
}

function PathChoice({ name, type }: { name: string; type?: string }) {
  return <span className="flex w-full min-w-0 items-center justify-between gap-3">
    <span className="min-w-0 truncate">{name}</span>
    {type ? <span className="shrink-0 text-xs text-[var(--color-text-3)]">{type}</span> : null}
  </span>;
}

function sampleCell(value: unknown) {
  if (value == null || value === '') return '';
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

function SamplePreview({ rows, className = '' }: { rows: unknown[]; className?: string }) {
  const records = rows.every(row => row && typeof row === 'object' && !Array.isArray(row)) ? rows as Record<string, unknown>[] : null;
  if (!records) return <pre className={`max-h-40 overflow-auto rounded border border-[var(--color-border)] bg-[var(--color-fill-1)] p-2 text-xs leading-5 text-[var(--color-text-1)] ${className}`}>{rows.map(row => sampleCell(row)).join('\n')}</pre>;
  const keys = [...new Set(records.flatMap(row => Object.keys(row)))].slice(0, 8);
  return <div className={`overflow-x-auto rounded-md border border-[var(--color-border)] ${className}`}>
    <table className="w-full border-collapse text-left text-sm leading-5">
      <thead className="bg-[var(--color-fill-1)] text-xs font-medium text-[var(--color-text-2)]"><tr>{keys.map(key => <th key={key} className="px-3 py-2 font-medium">{key}</th>)}</tr></thead>
      <tbody>{records.map((row, index) => <tr key={index} className="border-t border-[var(--color-border)]">{keys.map(key => <td key={key} className="px-3 py-2 text-[var(--color-text-1)]">{sampleCell(row[key])}</td>)}</tr>)}</tbody>
    </table>
  </div>;
}

interface EditorProps { tableKey?: string; field: FormFieldSchema; fields: FormFieldSchema[]; patch: (key: string, next: Partial<FormFieldSchema>) => void }
export function FieldFetchEditor({ field, fields, patch, tableKey }: EditorProps) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [catalog, setCatalog] = useState<Catalog>();
  const [error, setError] = useState('');
  const [draft, setDraft] = useState<FormFieldSchema>();
  const [guide, setGuide] = useState<GuideKind | null>(null);
  const [guideShift, setGuideShift] = useState(0);
  useEffect(() => { if (api.ready) void api.fieldCatalog().then(result => setCatalog(result as Catalog)).catch(() => setError(t('itsm.fetchEditor.catalogFailed'))); }, [api.ready, api.fieldCatalog, field.fetch?.integration_id, t]);
  useEffect(() => { setDraft(undefined); setGuide(null); }, [field.key]);
  useEffect(() => { if (!draft?.fetch) setGuide(null); }, [draft]);
  const guideOpen = guide !== null && !!draft?.fetch;
  useEffect(() => {
    if (!guideOpen) { setGuideShift(0); return; }
    const fit = () => {
      const spareRight = (window.innerWidth - FORM_WIDTH) / 2;
      setGuideShift(spareRight >= GUIDE_WIDTH + 16 ? 0 : Math.max(0, GUIDE_WIDTH + 16 - spareRight));
    };
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, [guideOpen]);
  const toggleGuide = (next: GuideKind) => setGuide(current => current === next ? null : next);
  const capability = catalog?.capabilities?.[field.type];
  const cfg = field.fetch;
  const source = cfg?.source === 'integration' ? cfg.integration_kind || catalog?.integrations.find(i => i.id === cfg.integration_id)?.kind || 'api' : cfg?.source || 'static';
  const title = capability?.mode === 'options' ? t('itsm.fetchEditor.optionsSource') : capability?.mode === 'table' ? t('itsm.fetchEditor.rowsSource') : t('itsm.fetchEditor.autoValue');
  if (!capability) return error ? <Alert type="error" message={error} /> : null;
  if ((tableKey ? !capability.sources.includes('api') : !capability.sources.length) || (cfg && (!capability.sources.includes(source) || cfg.mode !== capability.mode))) return cfg ? <Alert type="warning" message={t('itsm.fetchEditor.unsupported')} action={<Button onClick={() => patch(field.key, { fetch: undefined })}>{t('itsm.fetchEditor.removeInvalid')}</Button>} /> : null;
  const resource = cfg?.source === 'integration' ? catalog?.integrations.find(i => i.id === cfg.integration_id)?.name : (cfg?.source === 'dictionary' ? catalog?.dictionaries : catalog?.tables)?.find(i => i.key === cfg?.resource_key)?.name;
  const replaceDraft = (items: FormFieldSchema[]): FormFieldSchema[] => items.map(item => item.key === field.key ? draft! : item.children ? { ...item, children: replaceDraft(item.children) } : item);
  return <div className="flex flex-col gap-4">
    <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{title}</span>
    <Select aria-label={title} value={source} options={[{ value: 'static', label: capability.mode === 'options' ? t('itsm.fetchEditor.custom') : t('itsm.fetchEditor.manualEntry') }, { value: 'api', label: 'API' }, { value: 'python', label: t('itsm.fetchEditor.pythonAction') }, { value: 'dictionary', label: t('itsm.fetchEditor.dictionary') }, { value: 'table', label: t('itsm.fetchEditor.table') }].filter(i => i.value === 'static' || ((!tableKey || i.value === 'api') && capability.sources.includes(i.value)))} onChange={value => {
      if (value === 'static') { patch(field.key, { fetch: undefined }); return; }
      setDraft({ ...structuredClone(field), fetch: { source: ['api', 'python'].includes(value) ? 'integration' : value, integration_kind: ['api', 'python'].includes(value) ? value : undefined, mode: capability.mode, trigger: 'change', inputs: value === 'python' ? { rows: [], params: {} } : {}, label_path: value === 'dictionary' ? 'label' : '', value_path: value === 'dictionary' ? 'value' : '' } as FieldFetchBinding });
    }} />
    {cfg && <><span className="truncate text-sm font-medium leading-5 text-[var(--color-text-2)]" title={resource}>{resource || t('itsm.fetchEditor.noResource')}</span><Button onClick={() => setDraft(structuredClone(field))}>{t('itsm.fetchEditor.configure')}</Button></>}
    {!cfg && tableKey && capability.mode === 'options' && <SubformOptions options={field.source?.options || []} tree={CASCADE_TYPES.has(field.type)} onChange={options => patch(field.key, { source: { type: 'static', options } })} />}
    {!cfg && !tableKey && capability.mode === 'options' && <Input.TextArea aria-label={t('itsm.fetchEditor.customOptions')} rows={3} placeholder={t('itsm.fetchEditor.customOptionsExample')} value={(field.source?.options || []).map(i => `${i.label}:${i.value}`).join('\n')} onChange={e => patch(field.key, { source: { type: 'static', options: e.target.value.split('\n').filter(Boolean).map(line => { const [label, value] = line.split(':'); return { label, value: value || label }; }) } })} />}
    {draft && <Modal formValue={draft} title={capability.mode === 'options' ? t('itsm.fetchEditor.configureOptions') : capability.mode === 'table' ? t('itsm.fetchEditor.configureRows') : t('itsm.fetchEditor.configureAutoValue')} open={!!draft} width={FORM_WIDTH} centered destroyOnHidden maskClosable={false} okText={t('itsm.fetchEditor.ok')} cancelText={t('itsm.common.cancel')} styles={{ body: { height: '70vh', overflowY: 'auto', padding: '16px 4px' } }} modalRender={node => {
      const draftCfg = draft.fetch;
      const draftCapability = catalog?.capabilities?.[draft.type];
      const draftKind = draftCfg?.source === 'integration' ? draftCfg.integration_kind || catalog?.integrations.find(item => item.id === draftCfg.integration_id)?.kind || 'api' : draftCfg?.source;
      const guideTitle = guide === 'advanced' ? t('itsm.fetchGuide.advancedTitle') : t('itsm.fetchGuide.title');
      const form = guideOpen && isValidElement(node) ? cloneElement(node as ReactElement<{ style?: CSSProperties }>, { style: { ...(node.props as { style?: CSSProperties }).style, borderTopRightRadius: 0, borderBottomRightRadius: 0, boxShadow: 'none' } }) : node;
      return <div className="relative" style={guideOpen && guideShift ? { transform: `translateX(-${guideShift}px)` } : undefined}>
        {form}
        {guideOpen && draftCfg?.mode && <aside className="pointer-events-auto absolute inset-y-0 left-full flex flex-col overflow-hidden rounded-r-lg border-l border-[var(--color-border)] bg-[var(--color-bg)]" style={{ width: GUIDE_WIDTH }} aria-label={guideTitle}>
          <div className="flex h-[60px] shrink-0 items-center justify-between gap-2 bg-[var(--color-modal-header-color)] px-4">
            <span className="min-w-0 truncate text-sm font-medium text-[var(--color-text-1)]" title={guideTitle}>{guideTitle}</span>
            <button type="button" className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center text-[var(--color-text-2)]" aria-label={t('itsm.ticket.close')} onClick={() => setGuide(null)}><CloseOutlined /></button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">{draftCapability && <FieldFetchGuide embedded mode={draftCfg.mode} source={draftKind === 'python' ? 'python' : draftCfg.source} number={draft.type === 'number'} tree={draftCapability.shape === 'tree'} fill={draftCapability.fill} advanced={guide === 'advanced'} />}</div>
        </aside>}
      </div>;
    }} onCancel={() => { setGuide(null); setDraft(undefined); }} onOk={() => { if (draft) { patch(field.key, { fetch: draft.fetch, source: draft.source }); setGuide(null); setDraft(undefined); } }}>
      {draft && <FieldFetchSettings key={draft.key} initialCatalog={catalog} field={draft} fields={replaceDraft(fields)} tableKey={tableKey} guide={guide} onGuide={toggleGuide} patch={(_, next) => setDraft(current => current ? { ...current, ...next } : current)} />}
    </Modal>}
  </div>;
}

export function FieldFetchSettings({ field, fields, patch, initialCatalog, tableKey, guide = null, onGuide }: EditorProps & { initialCatalog?: Catalog; guide?: GuideKind | null; onGuide?: (next: GuideKind) => void }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [catalog, setCatalog] = useState<Catalog>(initialCatalog || { integrations: [], tables: [], dictionaries: [] });
  const [error, setError] = useState('');
  const [testValues, setTestValues] = useState<Record<string, unknown>>({});
  const [sample, setSample] = useState<{ data: unknown }>();
  const [output, setOutput] = useState<Record<string, unknown>>();
  const [busy, setBusy] = useState(false);
  const [resultAt, setResultAt] = useState<'test' | 'verify'>('verify');
  const request = useRef(0);
  const mapping = useRef<HTMLDetailsElement>(null);
  const cfg = field.fetch;
  useEffect(() => { if (api.ready && !initialCatalog) void api.fieldCatalog().then(result => setCatalog(result as Catalog)).catch(() => setError(t('itsm.fetchEditor.catalogFailed'))); }, [api.ready, api.fieldCatalog, initialCatalog, t]);
  useEffect(() => () => { request.current++; }, []);
  const reset = () => { request.current++; setSample(undefined); setOutput(undefined); setError(''); setBusy(false); };
  const update = (next: Partial<FieldFetchBinding>) => { request.current++; setBusy(false); setOutput(undefined); setError(''); patch(field.key, { fetch: { ...cfg!, ...next } }); };
  const capability = catalog.capabilities?.[field.type];
  const choices = capability?.mode === 'options';
  const isTable = capability?.mode === 'table';
  const title = choices ? t('itsm.fetchEditor.optionsSource') : isTable ? t('itsm.fetchEditor.rowsSource') : t('itsm.fetchEditor.autoValue');
  const kind = cfg?.integration_kind || catalog.integrations.find(item => item.id === cfg?.integration_id)?.kind || 'api';
  const python = cfg?.source === 'integration' && kind === 'python';
  const dictionary = cfg?.source === 'dictionary';
  const directTable = cfg?.source === 'table' && !cfg.transform_id;
  const tableColumns = catalog.tables.find(t => t.key === cfg?.resource_key)?.columns || [];
  const apiSchema = !python && cfg?.source === 'integration' ? catalog.integrations.find(i => i.id === cfg.integration_id)?.request_schema : undefined;
  const simpleProperties = Object.fromEntries(Object.entries(apiSchema?.properties || {}).filter(([, value]) => !['array', 'object'].includes(value.type || '')));
  const simpleSchema = apiSchema ? { ...apiSchema, properties: simpleProperties } : undefined;
  const scope = tableKey ? fields.find(item => item.key === tableKey)?.children || [] : fields;
  const dependencyFields = scope.filter(f => f.key !== field.key && f.state !== 'hidden');
  const sourceValue = cfg?.source === 'integration' ? kind : cfg?.source || 'static';
  const row = (label: React.ReactNode, child: React.ReactNode, className = '') => <div key={typeof label === 'string' ? label : undefined} className={`flex flex-col gap-2 text-sm ${className}`}><span className="font-medium leading-5 text-[var(--color-text-2)]">{label}</span>{child}</div>;
  const sourceOptions = [{ value: 'static', label: choices ? t('itsm.fetchEditor.custom') : t('itsm.fetchEditor.manualEntry') }, { value: 'api', label: 'API' }, { value: 'python', label: t('itsm.fetchEditor.pythonAction') }, { value: 'dictionary', label: t('itsm.fetchEditor.dictionary') }, { value: 'table', label: t('itsm.fetchEditor.table') }].filter(i => i.value === 'static' || ((!tableKey || i.value === 'api') && capability?.sources.includes(i.value)));
  const targetColumns = String(field.props?.columns || '').split('\n').filter(line => line.includes(':')).map(line => { const [label, key, type] = line.split(':').map(v => v.trim()); return { label, key, type: type === 'number' ? 'number' : 'string' }; });
  const localizeRootPath = (paths: SamplePath[]) => paths.map(path => path.value ? path : { ...path, label: `${t('itsm.fetchEditor.wholeResponse')} · ${path.type}` });
  const paths = sample ? localizeRootPath(samplePaths(sample.data)) : [];
  const chosenList = cfg?.transform_id ? '' : cfg?.list_path || (sample ? listPath(sample.data) : undefined);
  const sampleList = sample ? sampleAt(sample.data, chosenList || '') : undefined;
  const rowPaths = Array.isArray(sampleList) && sampleList.length ? localizeRootPath(samplePaths(sampleList[0])) : [];
  const columnPaths: SamplePath[] = tableColumns.map(c => ({ value: c.key, label: `${c.key} · ${c.type}`, type: ['number', 'integer', 'float'].includes(c.type) ? 'number' : c.type }));
  const optionsFor = (type: string) => compatiblePaths(directTable ? columnPaths : rowPaths.filter(p => capability?.shape !== 'tree' || !p.value.startsWith('children.')), type);
  const displayType = (type?: string) => {
    if (!type) return undefined;
    if (type === 'string') return t('itsm.fetchGuide.text');
    if (['number', 'integer', 'float'].includes(type)) return t('itsm.fetchGuide.number');
    const fieldKey = `itsm.field.${type}`;
    const named = t(fieldKey);
    return named === fieldKey ? type : named;
  };
  const choiceProps = (options: { value?: string | number; label?: string; type?: string; name?: string }[]) => ({
    className: 'min-w-0 [&_.ant-select-selection-item]:w-full',
    optionRender: (option: { data: { value?: string | number; label?: string; type?: string; name?: string } }) => <PathChoice name={option.data.name || pathName(option.data)} type={displayType(option.data.type)} />,
    labelRender: (option: { value?: string | number; label?: ReactNode }) => {
      const current = options.find(item => item.value === option.value);
      return current ? <PathChoice name={current.name || pathName(current)} type={displayType(current.type)} /> : option.label;
    },
  });
  const mappingSelect = (label: string, value: string | undefined, options: SamplePath[], change: (v: string) => void, className = '') => {
    const mapped = value && !options.some(o => o.value === value) ? [{ value, label: t('itsm.fetchEditor.currentConfiguration', undefined, { value }), type: '' }, ...options] : options;
    return row(label,
      <Select aria-label={label} showSearch optionFilterProp="label" allowClear value={value === '' && options.some(o => o.value === '') ? '' : value || undefined} placeholder={sample || directTable ? t('itsm.fetchEditor.searchResponseField') : t('itsm.fetchEditor.testFirst')}
        options={mapped} {...choiceProps(mapped)}
        onChange={v => change(v || '')} />, className);
  };
  if (!capability) return error ? <Alert type="error" message={error} /> : null;
  if ((tableKey ? !capability.sources.includes('api') : !capability.sources.length) || (cfg && (!capability.sources.includes(sourceValue) || cfg.mode !== capability.mode))) return cfg ? <Alert type="warning" message={t('itsm.fetchEditor.unsupported')} action={<Button onClick={() => patch(field.key, { fetch: undefined })}>{t('itsm.fetchEditor.removeInvalid')}</Button>} /> : null;

  const test = async (inspect: boolean) => {
    const seq = ++request.current;
    setResultAt(inspect ? 'test' : 'verify');
    setBusy(true); setError(''); setOutput(undefined);
    try {
      const result = await api.fetchField({ preview: true, inspect, schema: { version: 1, fields }, field: tableKey ? tableKey + '.' + field.key : field.key, values: tableKey ? { [tableKey]: [testValues] } : testValues }) as Record<string, unknown>;
      if (seq !== request.current) return;
      if (!inspect) { setOutput(Object.fromEntries(Object.entries(result).filter(([key]) => key !== 'receipt'))); return; }
      const data = result.sample;
      setSample({ data });
      const next: Partial<FieldFetchBinding> = {};
      const path = cfg!.transform_id ? '' : listPath(data);
      const rows = sampleAt(data, path || '');
      const leaves = Array.isArray(rows) && rows.length ? samplePaths(rows[0]) : [];
      if (cfg!.mode !== 'value' && !cfg!.list_path && path !== undefined && !cfg!.transform_id && cfg!.source === 'integration') next.list_path = path;
      if (choices) {
        if (!cfg!.label_path) next.label_path = ['label', 'name', 'title', 'text'].find(k => leaves.some(p => p.value === k && p.type === 'string'));
        if (!cfg!.value_path) next.value_path = ['value', 'id', 'key'].find(k => leaves.some(p => p.value === k && ['number', 'string'].includes(p.type)));
      } else if (isTable) {
        next.columns = { ...cfg!.columns };
        for (const c of targetColumns) if (!next.columns[c.key] && leaves.some(p => p.value === c.key && p.type === c.type)) next.columns[c.key] = c.key;
      } else if (!cfg!.value_path) {
        const candidates = compatiblePaths(samplePaths(data), field.type === 'number' ? 'number' : 'string');
        if (candidates.length === 1) next.value_path = candidates[0].value;
      }
      update(next);
    } catch (e) { if (seq === request.current) setError(e instanceof Error ? e.message : t('itsm.fetchEditor.testFailed')); }
    finally { if (seq === request.current) setBusy(false); }
  };
  const guideLink = (kind: GuideKind, label: string) => onGuide ? <button type="button" className="shrink-0 cursor-pointer text-xs font-normal text-[var(--color-text-3)] underline decoration-[var(--color-text-3)] underline-offset-[3px] hover:text-[var(--color-primary)] hover:decoration-[var(--color-primary)]" aria-expanded={guide === kind} onClick={event => { event.preventDefault(); event.stopPropagation(); onGuide(kind); }}>{label}</button> : null;
  const startOpen = (hasContent: boolean) => (node: HTMLDetailsElement | null) => { if (node && node.dataset.ready !== '1') { node.open = hasContent; node.dataset.ready = '1'; } };
  const sectionSummary = 'flex cursor-pointer list-none items-center justify-between gap-3 text-sm font-medium leading-5 text-[var(--color-text-2)] [&::-webkit-details-marker]:hidden [&::marker]:content-none';
  return <div className="flex flex-col gap-5">
    <div className="flex flex-col gap-2">
    <div className="flex items-center justify-between gap-3">
      <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{title}</span>
      {cfg ? guideLink('steps', t('itsm.fetchGuide.title')) : null}
    </div>
    <Select aria-label={title} showSearch optionFilterProp="label" value={sourceValue} options={sourceOptions} onChange={source => {
      reset(); patch(field.key, { fetch: source === 'static' ? undefined : { source: ['api', 'python'].includes(source) ? 'integration' : source, integration_kind: ['api', 'python'].includes(source) ? source : undefined, mode: capability.mode, trigger: 'change', inputs: source === 'python' ? { rows: [], params: {} } : {}, label_path: source === 'dictionary' ? 'label' : '', value_path: source === 'dictionary' ? 'value' : '' } as FieldFetchBinding, source: { type: 'static', options: field.source?.options || [] } });
    }} />
    </div>
    {!cfg && tableKey && choices && <SubformOptions options={field.source?.options || []} tree={CASCADE_TYPES.has(field.type)} onChange={options => patch(field.key, { source: { type: 'static', options } })} />}
    {!cfg && !tableKey && choices && <Input.TextArea aria-label={t('itsm.fetchEditor.customOptions')} rows={3} placeholder={t('itsm.fetchEditor.customOptionsExample')} value={(field.source?.options || []).map(i => `${i.label}:${i.value}`).join('\n')} onChange={e => patch(field.key, { source: { type: 'static', options: e.target.value.split('\n').filter(Boolean).map(line => { const [label, value] = line.split(':'); return { label, value: value || label }; }) } })} />}
    {cfg && <>
      {cfg.source === 'integration' ? row(python ? t('itsm.fetchEditor.pythonAction') : <span className="inline-flex w-full items-center justify-between gap-3"><span className="inline-flex items-center">API<FieldTip tip={t('itsm.fetchEditor.apiHint')} /></span><a href="/itsp/form/integrations" target="_blank" rel="noreferrer" className="shrink-0 text-sm font-normal text-[var(--color-primary)]">{t('itsm.fetchEditor.configureExternalApi')}</a></span>, <Select aria-label={python ? t('itsm.fetchEditor.pythonAction') : 'API'} showSearch optionFilterProp="label" placeholder={t('itsm.bindings.searchAndSelect')} value={cfg.integration_id} options={[
        ...catalog.integrations.filter(i => i.kind === kind).map(i => ({ value: i.id, label: python ? i.name : `${i.transport === 'external' ? t('itsm.fetchEditor.externalApi') : t('itsm.fetchEditor.configured')} · ${i.name}` })),
        ...(!python ? (catalog.gateways || []).map(g => ({ value: `gateway:${g.method}:${g.path}`, label: `${t('itsm.fetchEditor.gateway')} · ${g.name} · ${g.method} ${g.path}` })) : []),
      ]} onChange={async value => {
        reset();
        const seq = request.current;
        let integration_id = value as number;
        if (typeof value === 'string') {
          const gateway = catalog.gateways?.find(g => `gateway:${g.method}:${g.path}` === value);
          if (!gateway) return;
          setBusy(true);
          try {
            const item = await api.bindFieldGateway({ path: gateway.path, method: gateway.method }) as Catalog['integrations'][number];
            if (seq !== request.current) return;
            setCatalog(current => ({ ...current, integrations: [...current.integrations.filter(i => i.id !== item.id), item] }));
            integration_id = item.id;
          } catch (e) { if (seq === request.current) { setError(e instanceof Error ? e.message : t('itsm.fetchEditor.gatewayFailed')); setBusy(false); } return; }
        }
        update({ integration_id, inputs: python ? { rows: [], params: {} } : {}, list_path: '', label_path: '', value_path: '', columns: {}, fill: {}, transform_id: undefined });
      }} />)
      : row(dictionary ? t('itsm.fetchEditor.dictionary') : t('itsm.fetchEditor.table'), <Select aria-label={dictionary ? t('itsm.fetchEditor.dictionary') : t('itsm.fetchEditor.table')} showSearch optionFilterProp="label" placeholder={t('itsm.bindings.searchAndSelect')} value={cfg.resource_key} options={(dictionary ? catalog.dictionaries : catalog.tables).map(i => ({ value: i.key, label: i.name }))} onChange={resource_key => { reset(); update({ resource_key, inputs: {}, list_path: '', label_path: dictionary ? 'label' : '', value_path: dictionary ? 'value' : '', columns: {}, fill: {}, transform_id: undefined }); }} />)}
      {apiSchema && Object.keys(simpleProperties).length > 0 && <details open={apiSchema.required?.some(k => k in simpleProperties) || undefined}><summary className="cursor-pointer text-sm leading-5">{t('itsm.fetchEditor.apiParameters')}</summary><div className="mt-2"><FieldParameterBindings tableLayout sameRow={Boolean(tableKey)} schema={simpleSchema} value={Object.fromEntries(Object.entries(cfg.inputs || {}).filter(([k]) => k in simpleProperties))} fields={dependencyFields} onChange={inputs => { reset(); update({ inputs: { ...Object.fromEntries(Object.entries(cfg.inputs || {}).filter(([k]) => !(k in simpleProperties))), ...inputs } }); }} /></div></details>}
      {tableKey && cfg.source === 'integration' && cfg.integration_id && !apiSchema && <details open><summary className="cursor-pointer text-sm leading-5">{t('itsm.fetchEditor.apiParameters')}</summary><FieldParameterBindings tableLayout sameRow value={cfg.inputs || {}} fields={dependencyFields} onChange={inputs => { reset(); update({ inputs }); }} /></details>}
      {directTable && <details className="group" ref={startOpen(Object.keys(cfg.inputs || {}).length > 0)}><summary className={sectionSummary}><span className="inline-flex items-center gap-2"><CaretRightOutlined aria-hidden className="text-xs text-[var(--color-text-2)] transition-transform duration-150 group-open:rotate-90" />{t('itsm.fetchEditor.filters')}</span><Button size="small" className="shrink-0 cursor-pointer px-1" color="primary" variant="text" icon={<PlusOutlined />} aria-label={t('itsm.bindings.addFilter')} disabled={tableColumns.every(column => column.key in (cfg.inputs || {}))} onClick={event => { event.preventDefault(); event.stopPropagation(); const details = event.currentTarget.closest('details'); if (details) details.open = true; const next = tableColumns.find(column => !(column.key in (cfg.inputs || {}))); if (!next) return; reset(); update({ inputs: { ...cfg.inputs, [next.key]: '' } }); }}>{t('itsm.bindings.addFilter')}</Button></summary><div className="mt-2 overflow-hidden rounded border border-[var(--color-border)]">{Object.keys(cfg.inputs || {}).length ? <FieldParameterBindings hideAdd tableLayout columns={tableColumns} value={cfg.inputs || {}} fields={dependencyFields} onChange={inputs => { reset(); update({ inputs }); }} /> : <div className="px-3 py-3 text-center text-sm text-[var(--color-text-3)]">{t('itsm.design.form.noData')}</div>}</div></details>}
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-3">
          <span className="inline-flex min-w-0 items-center gap-3">
            <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.fetchEditor.sampleData')}</span>
            {sample && !(Array.isArray(sampleList) && sampleList.length === 0) && <span className="inline-flex items-center gap-1 text-xs text-[var(--color-success)]"><CheckCircleOutlined className="text-sm" />{t('itsm.fetchEditor.sampleFetched')}</span>}
          </span>
          <span className="inline-flex shrink-0 items-center gap-3">
            {Array.isArray(sampleList) && sampleList.length > 0 && <span className="text-xs text-[var(--color-text-3)]">{t('itsm.fetchEditor.sampleLimit')}</span>}
            <Button aria-label={t('itsm.fetchEditor.testAndSelect')} icon={<PlayCircleOutlined aria-hidden className="text-sm" />} loading={busy && resultAt === 'test'} disabled={busy || (cfg.source === 'integration' ? !cfg.integration_id : !cfg.resource_key)} onClick={() => { if (mapping.current) mapping.current.open = true; void test(true); }}>{t('itsm.fetchEditor.testAndSelect')}</Button>
          </span>
        </div>
        {!sample && !(resultAt === 'test' && error) && <div className="rounded-md bg-[var(--color-fill-1)] px-3 py-2 text-center text-xs text-[var(--color-text-3)]">{t('itsm.fetchEditor.samplePending')}</div>}
        {Array.isArray(sampleList) && sampleList.length > 0 && <SamplePreview rows={sampleList.slice(0, 3)} />}
        {!Array.isArray(sampleList) && sampleList && typeof sampleList === 'object' && <SamplePreview rows={[sampleList]} />}
        {sample && Array.isArray(sampleList) && sampleList.length === 0 && <Alert type="info" message={directTable ? t('itsm.fetchEditor.noTableSample') : t('itsm.fetchEditor.emptyResponse')} />}
        {resultAt === 'test' && error && <Alert type="error" showIcon message={error} />}
      </div>
      {!dictionary && <details className="group" ref={node => { mapping.current = node; startOpen(true)(node); }}><summary className={sectionSummary}><span className="inline-flex items-center gap-2"><CaretRightOutlined aria-hidden className="text-xs text-[var(--color-text-2)] transition-transform duration-150 group-open:rotate-90" />{choices ? t('itsm.fetchEditor.optionMapping') : isTable ? t('itsm.fetchEditor.columnMapping') : t('itsm.fetchEditor.fillField')}</span></summary><div className="mt-2"><div className="grid grid-cols-1 gap-3 rounded border border-[var(--color-border)] p-3 md:grid-cols-2">
        {cfg.mode !== 'value' && cfg.source === 'integration' && !cfg.transform_id && mappingSelect(t('itsm.fetchEditor.returnList'), cfg.list_path, paths.filter(p => p.type === 'array'), list_path => update({ list_path, label_path: '', value_path: '', columns: {} }), 'md:col-span-2')}
        {choices && <>{mappingSelect(t('itsm.fetchEditor.displayName'), cfg.label_path, optionsFor('string'), label_path => update({ label_path }))}{mappingSelect(t('itsm.fetchEditor.optionValue'), cfg.value_path, optionsFor('scalar'), value_path => update({ value_path }))}</>}
        {cfg.mode === 'value' && mappingSelect(t('itsm.fetchEditor.fillValue'), cfg.transform_id ? cfg.value_path : [cfg.list_path, cfg.value_path].filter(Boolean).join('.'), directTable ? compatiblePaths(columnPaths, field.type === 'number' ? 'number' : 'string').map(p => ({ ...p, value: `0.${p.value}` })) : compatiblePaths(paths, field.type === 'number' ? 'number' : 'string'), value_path => update(cfg.transform_id ? { value_path } : { list_path: '', value_path }), 'md:col-span-2')}
        {isTable && (targetColumns.length ? targetColumns.map(c => mappingSelect(t('itsm.fetchEditor.columnLabel', undefined, { name: c.label }), cfg.columns?.[c.key], optionsFor(c.type), path => { const columns = { ...cfg.columns }; if (path) columns[c.key] = path; else delete columns[c.key]; update({ columns }); })) : <span className="text-xs md:col-span-2">{t('itsm.fetchEditor.defineColumnsFirst')}</span>)}
        {capability.shape === 'tree' && <span className="text-xs text-[var(--color-text-3)] md:col-span-2">{t('itsm.fetchEditor.childrenHint')}</span>}
      </div></div></details>}
      {capability.fill && <details className="group" ref={startOpen(Object.keys(cfg.fill || {}).length > 0)}><summary className={sectionSummary}><span className="inline-flex items-center gap-2"><CaretRightOutlined aria-hidden className="text-xs text-[var(--color-text-2)] transition-transform duration-150 group-open:rotate-90" /><span className="inline-flex items-center">{t('itsm.fetchEditor.fillOtherFields')}<span className="inline-flex items-center leading-none" onClick={event => event.stopPropagation()}><FieldTip tip={t('itsm.fetchEditor.fillOtherFieldsHint')} /></span></span></span><Button size="small" className="shrink-0 cursor-pointer px-1" color="primary" variant="text" icon={<PlusOutlined />} aria-label={t('itsm.fetchEditor.addFill')} onClick={event => { event.preventDefault(); event.stopPropagation(); const details = event.currentTarget.closest('details'); if (details) details.open = true; const f = dependencyFields.find(item => ['input', 'textarea', 'number'].includes(item.type) && !['readonly', 'disabled'].includes(item.state || '') && !(item.key in (cfg.fill || {}))); if (f) update({ fill: { ...cfg.fill, [f.key]: 'value' } }); }}>{t('itsm.fetchEditor.addFill')}</Button></summary><div className="mt-2 overflow-hidden rounded-md border border-[var(--color-border)]"><div className="grid grid-cols-[minmax(0,1fr)_28px_minmax(0,1fr)_32px] items-center gap-x-2 bg-[var(--color-fill-1)] px-3 py-2 text-xs font-medium text-[var(--color-text-2)]"><span>{t('itsm.fetchEditor.sourceField')}</span><span /><span>{t('itsm.fetchEditor.targetField')}</span><span /></div>{Object.keys(cfg.fill || {}).length ? Object.entries(cfg.fill || {}).map(([target, path]) => <div key={target} className="grid grid-cols-[minmax(0,1fr)_28px_minmax(0,1fr)_32px] items-center gap-x-2 border-t border-[var(--color-border)] px-3 py-2">{(() => { const sourceChoices = (() => { const opts = optionsFor(dependencyFields.find(f => f.key === target)?.type === 'number' ? 'number' : 'string'); return typeof path === 'string' && path && !opts.some(o => o.value === path) ? [{ value: path, label: t('itsm.fetchEditor.currentConfiguration', undefined, { value: path }), type: '' }, ...opts] : opts; })(); return <Select aria-label={t('itsm.fetchEditor.fillValueSource')} showSearch optionFilterProp="label" allowClear value={typeof path === 'string' && path ? path : undefined} placeholder={sample || directTable ? t('itsm.fetchEditor.searchResponseField') : t('itsm.fetchEditor.testFirst')} options={sourceChoices} {...choiceProps(sourceChoices)} onChange={value => update({ fill: { ...cfg.fill, [target]: value || '' } })} />; })()}<ArrowRightOutlined aria-hidden className="justify-self-center text-sm text-[var(--color-text-3)]" />{(() => { const targetChoices = dependencyFields.filter(f => ['input', 'textarea', 'number'].includes(f.type) && !['readonly', 'disabled'].includes(f.state || '')).map(f => ({ value: f.key, label: f.label, name: f.label, type: f.type })); return <Select aria-label={t('itsm.fetchEditor.fillTarget')} showSearch optionFilterProp="label" value={target} options={targetChoices} {...choiceProps(targetChoices)} onChange={key => { const fill = { ...cfg.fill }; const previous = typeof fill[target] === 'string' ? fill[target] : ''; delete fill[target]; const nextType = dependencyFields.find(item => item.key === key)?.type === 'number' ? 'number' : 'string'; fill[key] = optionsFor(nextType).some(option => option.value === previous) ? previous : ''; update({ fill }); }} />; })()}<Button type="text" size="small" className="justify-self-center !text-[var(--color-text-3)] hover:!text-[var(--color-fail)]" icon={<DeleteOutlined />} aria-label={t('itsm.common.delete')} onClick={() => { const fill = { ...cfg.fill }; delete fill[target]; update({ fill }); }} /></div>) : <div className="border-t border-[var(--color-border)] px-3 py-3 text-center text-sm text-[var(--color-text-3)]">{t('itsm.design.form.noData')}</div>}</div></details>}
      <div className="flex flex-col gap-3">
      {cfg.mode !== 'options' && <Checkbox checked={!cfg.enforce} onChange={e => update({ enforce: !e.target.checked })}>{t('itsm.fetchEditor.allowManualChanges')}</Checkbox>}
      <div className="flex items-center justify-end gap-3">
        {resultAt === 'verify' && output ? <span className="mr-auto inline-flex items-center gap-1 text-xs text-[var(--color-success)]"><CheckCircleOutlined className="text-sm" />{choices ? t('itsm.fetchEditor.optionsMapped', undefined, { count: (output.options as unknown[])?.length || 0 }) : isTable ? t('itsm.fetchEditor.rowsMapped', undefined, { count: (output.value as unknown[])?.length || 0 }) : t('itsm.fetchEditor.valueMapped', undefined, { value: String(output.value) })}</span> : !(resultAt === 'verify' && error) && <span className="mr-auto text-xs text-[var(--color-text-3)]">{t('itsm.fetchEditor.verifyScope')}</span>}
        <Button aria-label={t('itsm.fetchEditor.verifyMapping')} icon={<SafetyCertificateOutlined aria-hidden className="text-sm" />} loading={busy && resultAt === 'verify'} disabled={busy || (cfg.source === 'integration' ? !cfg.integration_id : !cfg.resource_key)} onClick={() => void test(false)}>{t('itsm.fetchEditor.verifyMapping')}</Button>
      </div>
      {resultAt === 'verify' && error && <Alert type="error" showIcon message={error} />}
      </div>
      <details className="group mb-4"><summary className="flex cursor-pointer list-none items-center justify-between gap-3 text-sm font-medium leading-5 text-[var(--color-text-2)] [&::-webkit-details-marker]:hidden [&::marker]:content-none"><span className="inline-flex items-center gap-2"><CaretRightOutlined aria-hidden className="text-xs text-[var(--color-text-2)] transition-transform duration-150 group-open:rotate-90" />{t('itsm.fetchEditor.advancedSettings')}</span>{guideLink('advanced', t('itsm.fetchGuide.advancedTitle'))}</summary><div className="mt-2 rounded border border-[var(--color-border)] p-4"><div className="flex flex-col gap-4">
        {python && row(t('itsm.fetchEditor.inputRows'), <Select aria-label={t('itsm.fetchEditor.inputRows')} showSearch optionFilterProp="label" value={typeof cfg.inputs?.rows === 'string' ? cfg.inputs.rows : ''} options={[{ value: '', label: t('itsm.fetchEditor.emptyRows') }, ...dependencyFields.filter(f => ['table', 'nestedTable'].includes(f.type)).map(f => ({ value: '${form.' + f.key + '}', label: f.label }))]} onChange={rows => { reset(); update({ inputs: { ...cfg.inputs, rows: rows || [] } }); }} />)}
        {python && <FieldParameterBindings tableLayout value={(cfg.inputs?.params as Record<string, unknown>) || {}} fields={dependencyFields} onChange={params => { reset(); update({ inputs: { ...cfg.inputs, rows: cfg.inputs?.rows || [], params } }); }} />}
        {!dictionary && <JsonInput key={`${sourceValue}:${cfg.integration_id}:${cfg.resource_key}`} label={t('itsm.fetchEditor.fullInputJson')} value={cfg.inputs || {}} onChange={inputs => { reset(); update({ inputs }); }} />}
        {!dictionary && <>
          {row(t('itsm.fetchEditor.manualListPath'), <Input aria-label={t('itsm.fetchEditor.manualListPath')} value={cfg.list_path} onChange={e => { setSample(undefined); update({ list_path: e.target.value }); }} />)}
          {row(t('itsm.fetchEditor.manualValuePath'), <Input aria-label={t('itsm.fetchEditor.manualValuePath')} value={cfg.value_path} onChange={e => update({ value_path: e.target.value })} />)}
          {choices && row(t('itsm.fetchEditor.manualNamePath'), <Input aria-label={t('itsm.fetchEditor.manualNamePath')} value={cfg.label_path} onChange={e => update({ label_path: e.target.value })} />)}
        </>}
        {isTable && <JsonInput key={`${sourceValue}:columns`} label={t('itsm.fetchEditor.manualColumnsJson')} value={cfg.columns || {}} onChange={columns => update({ columns: columns as Record<string, string> })} />}
        {!tableKey && row(t('itsm.fetchEditor.transformResult'), <Select aria-label={t('itsm.fetchEditor.transformResult')} showSearch optionFilterProp="label" allowClear value={cfg.transform_id} options={catalog.integrations.filter(i => i.kind === 'python').map(i => ({ value: i.id, label: i.name }))} onChange={transform_id => { reset(); update({ transform_id }); }} />)}
        {cfg.transform_id && <FieldParameterBindings tableLayout value={cfg.transform_params || {}} fields={dependencyFields} onChange={transform_params => { reset(); update({ transform_params }); }} />}
        {row(t('itsm.fetchEditor.fetchTiming'), <Select aria-label={t('itsm.fetchEditor.fetchTiming')} value={cfg.trigger || 'change'} options={[{ value: 'change', label: t('itsm.fetchEditor.onLoadOrChange') }, { value: 'manual', label: t('itsm.fetchEditor.manualRefresh') }]} onChange={trigger => update({ trigger })} />)}
        <JsonInput label={tableKey ? t('itsm.fetchEditor.testRowsJson') : t('itsm.fetchEditor.testFormJson')} value={testValues} onChange={value => { reset(); setTestValues(value); }} />
        {(sample || output) && <pre className="max-h-56 overflow-auto rounded bg-[var(--color-fill-1)] p-2 text-xs">{JSON.stringify(output || sample?.data, null, 2)}</pre>}
      </div></div></details>
    </>}
  </div>;
}
