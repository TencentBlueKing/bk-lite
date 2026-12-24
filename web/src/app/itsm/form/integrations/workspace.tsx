'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { UserNames } from '@/app/itsm/components/user-names';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmListTabs, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { useRouter } from 'next/navigation';
import { ItsmDrawer, usePageLeave } from '../../components/interaction-surfaces';
import { ItsmBackButton } from '@/app/itsm/components/back-button';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiOutlined, ClusterOutlined, CheckCircleOutlined, CodeOutlined, InboxOutlined, PlayCircleOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons';
import { Alert, Button, Checkbox, Input, Select, Space, Switch, Tabs, Tag, Typography, Upload, message as antdMessage } from 'antd';
import CustomTable from '../../components/itsm-list-table';
import { JobCatalog } from './job-catalog';
import { FieldRow } from '../../components/field-row';
import { useItsmApi } from '../../api/useItsmApi';
import OpenApiDocsDetail from '@/app/system-manager/(pages)/settings/openapi-docs/OpenApiDocsDetail';
import { flattenOpenApiCatalog, generateSamplePayload } from '@/app/system-manager/utils/openapiDocs';
import type { OpenAPIDocsCatalog } from '@/app/system-manager/api/settings';
import { parseInputs, PYTHON_EXAMPLE, readPythonFile, type IntegrationItem, type IntegrationKind, type IntegrationResult } from './helpers';
import { useTranslation } from '@/utils/i18n';

type IntegrationTab = IntegrationKind | 'job';

type Translate = ReturnType<typeof useTranslation>['t'];
const statusLabel = (status: string, t: Translate) => t(`itsm.integration.status.${status}`, status);

export default function IntegrationWorkspace({ integrationId, mode = "configure" }: { integrationId?: string; mode?: string }) {
  const { t } = useTranslation();
  const router = useRouter();
  const [baseline,setBaseline]=useState('');
  const [pageError,setPageError]=useState('');
  const api = useItsmApi();
  const [message, contextHolder] = antdMessage.useMessage();
  const notifyError = useCallback((error: unknown) => { void showItsmError(error, t('itsm.common.operationFailed'), message.error); }, [message, t]);
  const [items, setItems] = useState<IntegrationItem[]>([]);
  const [catalog, setCatalog] = useState<OpenAPIDocsCatalog>();
  const [kind, setKind] = useState<IntegrationTab>('api');
  useEffect(()=>{const saved=sessionStorage.getItem('itsm:integration:kind');if(saved && ['api','python','job','todo'].includes(saved))setKind(saved as IntegrationTab);setKeyword(sessionStorage.getItem('itsm:integration:search')||'');},[]);
  const [keyword, setKeyword] = useState('');
  const [permissions, setPermissions] = useState({ can_add: false, can_edit: false });
  const [draft, setDraft] = useState<IntegrationItem>();
  const [editorLoading, setEditorLoading] = useState(false);
  const editorRequest = useRef(0);
  const [nameError, setNameError] = useState('');
  const [selected, setSelected] = useState<IntegrationItem>();
  const [savedUrl, setSavedUrl] = useState<string>();
  const [historyQuery, setHistoryQuery] = useState<Record<string, string>>({});
  const historyRequest = useRef(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const refreshHistory = async (id: number, query: Record<string, string>) => {
    const sequence = ++historyRequest.current;
    setHistoryLoading(true);
    try {
      const detail = await api.getIntegration(id, query) as IntegrationItem;
      if (sequence === historyRequest.current) { setSelected(detail); setHistoryQuery(query); }
    } catch (error) { if (sequence === historyRequest.current) notifyError(error); }
    finally { if (sequence === historyRequest.current) setHistoryLoading(false); }
  };
  const historyControls = (kind: 'run' | 'delivery') => {
    const pageSize = Number(historyQuery[`${kind}_page_size`] || 20);
    const change = (page: number, size: number, status = historyQuery[`${kind}_status`] || '') => {
      if (!selected) return;
      const next = size === pageSize && status === (historyQuery[`${kind}_status`] || '') && page === (selected[`${kind}_page`] ?? 1) + 1;
      void refreshHistory(selected.id, {...historyQuery, [`${kind}_page`]: String(page), [`${kind}_page_size`]: String(size),
        [`${kind}_after`]: next ? selected[`${kind}_next_cursor`] || '' : '', [`${kind}_status`]: status});
    };
    return {
      pagination: { current: selected?.[`${kind}_page`] ?? 1, pageSize, total: selected?.[`${kind}_count`] ?? 0,
        onChange: (page: number, size: number) => change(size === pageSize ? page : 1, size) },
      filter: <Select aria-label={t('itsm.integration.recordStatus')} className="mb-3 min-w-32" value={historyQuery[`${kind}_status`] || ''} onChange={value => change(1, pageSize, value)}
        options={[{value:'',label:t('itsm.integration.allStatuses')}, ...['running', 'pending', 'failed', 'unknown', 'done', 'superseded'].filter(value => kind === 'delivery' || ['done','failed','running'].includes(value)).map(value=>({value,label:statusLabel(value,t)}))]} />,
    };
  };
  const [input, setInput] = useState('{}');
  const [result, setResult] = useState<IntegrationResult>();
  const [busy, setBusy] = useState(false);
  const leave=usePageLeave(!!draft && JSON.stringify(draft)!==baseline);
  const recordsRoute = Boolean(integrationId && mode === 'records');
  const [docTab, setDocTab] = useState('params');
  const rows = useMemo(() => flattenOpenApiCatalog(catalog), [catalog]);
  const endpoints = rows.filter(row => row.kind === 'internal');
  const endpoint = endpoints.find(row => row.path === `/openapi/v1/${draft?.config.path}` && row.method === draft?.config.method);

  const load = useCallback(async () => {
    const data = await api.listIntegrations() as { items: IntegrationItem[]; can_add: boolean; can_edit: boolean };
    setItems(data.items); setPermissions(data);
  }, [api.listIntegrations]);
  useEffect(() => { if (api.ready) void load().catch(notifyError); }, [api.ready, load, notifyError]);
  useEffect(() => {
    if (!api.ready || draft?.kind !== 'api') return;
    let live = true;
    void api.integrationCatalog().then(value => { if (live) setCatalog(value as OpenAPIDocsCatalog); }).catch(error => { if (live) notifyError(error); });
    return () => { live = false; };
  }, [api.ready, api.integrationCatalog, draft?.kind, notifyError]);

  const tokenHint = draft?.has_token && (draft.config.url === savedUrl ? t('itsm.integration.tokenConfiguredKeep') : t('itsm.integration.tokenAddressChanged'));
  const patchConfig = (value: IntegrationItem['config']) => setDraft(current => current ? { ...current, config: { ...current.config, ...value } } : current);
  const save = async () => {
    if (!draft?.name.trim()) { setNameError(t('itsm.integration.integrationNameRequired')); return; }
    setNameError('');
    setBusy(true);
    try {
      const saved = await api.saveIntegration({ name: draft.name.trim(), kind: draft.kind, config: draft.config, is_enabled: draft.is_enabled }, draft.id || undefined);
      const updated = saved as IntegrationItem;
      setSavedUrl(updated.config?.url); setDraft(updated); setBaseline(JSON.stringify(updated)); await load(); message.success(t('itsm.common.save'));
      if (!draft.id && integrationId?.startsWith('new-')) router.replace(`/itsp/form/integrations/${(saved as {id:number}).id}/configure`);
    } catch (error) { notifyError(error); } finally { setBusy(false); }
  };
  const blankDraft = (newKind: IntegrationKind): IntegrationItem => ({ id: 0, name: '', kind: newKind, is_enabled: true, updated_by: '', config: newKind === 'python' ? { script: PYTHON_EXAMPLE, filename: 'transform.py' } : {} });
  const openCreate = () => {
    if (kind === 'job') return;
    const initial = blankDraft(kind);
    editorRequest.current += 1;
    setNameError(''); setPageError(''); setSavedUrl(undefined); setDraft(initial); setBaseline(JSON.stringify(initial));
  };
  const openEditor = (id: number) => {
    const request = ++editorRequest.current;
    setNameError(''); setPageError(''); setEditorLoading(true);
    void api.getIntegration(id).then(value => {
      if (request !== editorRequest.current) return;
      const detail = value as IntegrationItem;
      setSavedUrl(detail.config.url); setBaseline(JSON.stringify(detail)); setDraft(detail);
    }).catch(error => { if (request === editorRequest.current) notifyError(error); }).finally(() => { if (request === editorRequest.current) setEditorLoading(false); });
  };
  const closeEditor = () => {
    editorRequest.current += 1;
    setEditorLoading(false); setDraft(undefined); setPageError('');
    if (integrationId && mode !== 'records') router.push('/itsp/form/integrations');
  };
  useEffect(()=>{
    if (!api.ready || !integrationId) return;
    let live=true;
    const request = ++editorRequest.current;
    setDraft(undefined);setSelected(undefined);setPageError('');setHistoryQuery({});setHistoryLoading(false);
    if (integrationId.startsWith('new-')) {
      const newKind=integrationId.slice(4) as IntegrationKind;
      if (!['api','python','todo'].includes(newKind)) {setPageError(t('itsm.integration.unknownKind'));return;}
      const initial=blankDraft(newKind);
      setNameError(''); setDraft(initial);setBaseline(JSON.stringify(initial));
    } else if (mode === 'records') {
      void api.getIntegration(Number(integrationId)).then(async value=>{
        if (!live || request !== editorRequest.current) return;
        const detail=value as IntegrationItem;
        setSelected(detail);setResult(undefined);
        const catalog=detail.kind === 'api' && detail.config.transport !== 'external' ? await api.integrationCatalog() as OpenAPIDocsCatalog : { services: [] };
        if(!live || request !== editorRequest.current)return;
        const definition=flattenOpenApiCatalog(catalog).find(row=>row.path===`/openapi/v1/${detail.config.path}` && row.method===detail.config.method);
        const sample=detail.kind==='python'?{rows:[{amount:100}],params:{rate:2}}:detail.kind==='todo'?{event:'test',event_id:crypto.randomUUID(),title:t('itsm.integration.todoTestTitle'),assignees:[]}:generateSamplePayload(detail.config.transport==='external'?detail.config.request_schema:definition?.requestSchema)||{};
        setInput(JSON.stringify(sample,null,2));
      }).catch(error=>{if(live && request === editorRequest.current)setPageError(error instanceof Error?error.message:t('itsm.integration.loadFailed'));});
    } else {
      setEditorLoading(true);
      void api.getIntegration(Number(integrationId)).then(value=>{
        if (!live || request !== editorRequest.current) return;
        const detail=value as IntegrationItem;
        setSavedUrl(detail.config.url);setBaseline(JSON.stringify(detail));setDraft(detail);
      }).catch(error=>{if(live && request === editorRequest.current)setPageError(error instanceof Error?error.message:t('itsm.integration.loadFailed'));})
        .finally(()=>{if(live && request === editorRequest.current)setEditorLoading(false);});
    }
    return ()=>{live=false;historyRequest.current++;};
  },[api.ready,integrationId,mode,api.getIntegration,api.integrationCatalog,t]);
  const test = async () => {
    if (!selected) return;
    setBusy(true); setResult(undefined);
    try { setResult(await api.testIntegration(selected.id, parseInputs(input, t)) as IntegrationResult); await refreshHistory(selected.id, historyQuery); }
    catch (error) { notifyError(error); } finally { setBusy(false); }
  };

  const deliveryActions = (row: NonNullable<IntegrationItem['deliveries']>[number]) => {
    if (!selected?.is_enabled || !permissions.can_edit) return null;
    const update = (request: Promise<unknown>) => {
      void request.then(() => refreshHistory(selected.id, historyQuery)).catch(notifyError);
    };
    if (row.status === 'unknown') return <ItsmRowActions items={[
      { key: 'received', label: t('itsm.integration.deliveryConfirmedReceived'), icon: <CheckCircleOutlined />, onClick: () => update(api.reconcileDelivery(selected.id, row.id, row.attempts, true)) },
      { key: 'retry', label: t('itsm.integration.deliveryConfirmedMissingRetry'), kind: 'retry', onClick: () => update(api.reconcileDelivery(selected.id, row.id, row.attempts, false)) },
    ]} />;
    if (row.status === 'failed') return <ItsmRowActions items={[
      { key: 'retry', label: t('itsm.common.retry'), kind: 'retry', onClick: () => update(api.retryDelivery(selected.id, row.id)) },
    ]} />;
    return null;
  };

  const usageNoteClass = '!px-3 !py-2 [&_.ant-alert-description]:text-xs [&_.ant-alert-description]:leading-5 [&_.ant-alert-icon]:text-base [&_.ant-alert-message]:mb-0.5 [&_.ant-alert-message]:text-sm [&_.ant-alert-message]:leading-5';
  const listNote = kind === 'python'
    ? { message: t('itsm.integration.pythonIsolationTitle'), description: t('itsm.integration.pythonIsolationHelp') }
    : kind === 'todo'
      ? { message: t('itsm.integration.todoPushTitle'), description: t('itsm.integration.todoPushHelp') }
      : null;
  const configForm = draft && <div className="flex flex-col gap-6" aria-label={t('itsm.integration.configSection')}>
        <FieldRow label={t('itsm.integration.name')} required error={nameError}><Input aria-label={t('itsm.integration.integrationName')} status={nameError ? 'error' : undefined} value={draft.name} onChange={event => { setNameError(''); setDraft({ ...draft, name: event.target.value }); }} maxLength={128} /></FieldRow>
        {draft.id > 0 && <FieldRow label={t('itsm.integration.enabled')}><Switch checked={draft.is_enabled} onChange={is_enabled => setDraft({ ...draft, is_enabled })} /></FieldRow>}
        {draft.kind === 'api' && <>
          <FieldRow label={t('itsm.integration.apiSource')}><Select aria-label={t('itsm.integration.apiSource')} className="w-full" value={draft.config.transport || 'gateway'} options={[{value: 'gateway', label: t('itsm.integration.platformGateway')}, {value: 'external', label: t('itsm.integration.externalApi')}]} onChange={transport => setDraft({ ...draft, config: transport === 'external' ? { transport, method: 'GET', url: '', request_schema: { type: 'object', properties: {} } } : { transport } })} /></FieldRow>
          {draft.config.transport === 'external' ? <>
            <Alert className={usageNoteClass} type="info" showIcon message={t('itsm.integration.externalApiResponseHint')} description={t('itsm.integration.externalApiHelp')} />
            <FieldRow label={t('itsm.integration.requestUrl')}><Input aria-label={t('itsm.integration.externalApiAddress')} value={draft.config.url} placeholder="https://api.example.com/items" onChange={e => patchConfig({ url: e.target.value })} /></FieldRow>
            <FieldRow label={t('itsm.integration.requestMethod')}><Select aria-label={t('itsm.integration.requestMethod')} className="w-full" value={draft.config.method || 'GET'} options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map(value => ({value, label: value}))} onChange={method => patchConfig({method})} /></FieldRow>
            <FieldRow label={t('itsm.integration.bearerToken')}><Input.Password aria-label={t('itsm.integration.externalApiToken')} autoComplete="new-password" value={draft.config.token} placeholder={tokenHint || t('itsm.integration.optionalEncryptedToken')} onChange={e => patchConfig({token:e.target.value})} /></FieldRow>
            <FieldRow label={t('itsm.integration.inputParameters')} align="start" extra={<Button type="text" size="small" className="shrink-0 px-1" icon={<PlusOutlined />} aria-label={t('itsm.integration.addInputParameter')} onClick={() => { const properties = draft.config.request_schema?.properties || {}; let n=1; while (`param_${n}` in properties) n++; patchConfig({request_schema:{...draft.config.request_schema,properties:{...properties,[`param_${n}`]:{type:'string'}}}}); }}>{t('itsm.integration.addInputParameter')}</Button>}><div className="flex w-full min-w-0 flex-col gap-2 overflow-x-auto">
              {Object.entries(draft.config.request_schema?.properties || {}).map(([name, spec], index) => <div className="grid min-w-[640px] grid-cols-[1fr_110px_70px_1fr_90px] items-center gap-2" key={name}>
                <Input aria-label={t('itsm.integration.externalParameterName', undefined, { index: index + 1 })} defaultValue={name} placeholder={t('itsm.integration.parameterName')} onBlur={e => { const next = e.target.value.trim(); if (next && next !== name && !(next in (draft.config.request_schema?.properties || {}))) patchConfig({request_schema: { ...draft.config.request_schema, required: (draft.config.request_schema?.required || []).map(k => k === name ? next : k), properties: Object.fromEntries(Object.entries(draft.config.request_schema?.properties || {}).map(([k,v]) => [k === name ? next : k,v])) }}); }} />
                <Select aria-label={t('itsm.integration.externalParameterType', undefined, { index: index + 1 })} value={spec.type} options={['string','integer','number','boolean','array','object'].map(value => ({value,label: value}))} onChange={type => patchConfig({request_schema:{...draft.config.request_schema,properties:{...draft.config.request_schema?.properties,[name]:{...spec,type}}}})} />
                <Checkbox aria-label={t('itsm.integration.externalParameterRequired', undefined, { index: index + 1 })} checked={draft.config.request_schema?.required?.includes(name)} onChange={e => patchConfig({request_schema: {...draft.config.request_schema, required: e.target.checked ? [...(draft.config.request_schema?.required || []), name] : (draft.config.request_schema?.required || []).filter(k => k !== name)}})}>{t('itsm.integration.required')}</Checkbox>
                <Input aria-label={t('itsm.integration.externalParameterDescription', undefined, { index: index + 1 })} placeholder={t('itsm.integration.parameterDescription')} value={spec.description} onChange={e => patchConfig({request_schema:{...draft.config.request_schema,properties:{...draft.config.request_schema?.properties,[name]:{...spec,description:e.target.value}}}})} />
                <Button onClick={() => patchConfig({request_schema:{...draft.config.request_schema,required:(draft.config.request_schema?.required || []).filter(k => k !== name),properties:Object.fromEntries(Object.entries(draft.config.request_schema?.properties || {}).filter(([k]) => k !== name))}})}>{t('itsm.integration.deleteParameter')}</Button>
              </div>)}
            </div></FieldRow>
          </> : <><FieldRow label={t('itsm.integration.platformEndpoint')}><Select className="w-full" aria-label={t('itsm.integration.platformEndpoint')} showSearch optionFilterProp="label" placeholder={t('itsm.integration.chooseRegisteredApi')} value={endpoint?.key} options={endpoints.map(row => ({ value: row.key, label: `${row.method} ${row.path} · ${row.summary || row.service}` }))} onChange={key => { const row = endpoints.find(item => item.key === key); if (row) patchConfig({ method: row.method, path: row.path.replace('/openapi/v1/', '') }); }} /></FieldRow>
          <FieldRow label={t('itsm.integration.apiDocumentation')} tip={t('itsm.integration.apiDocumentationHint')}>
            {endpoint && <OpenApiDocsDetail embedded selectedRow={endpoint} activeTab={docTab} onTabChange={setDocTab} />}
          </FieldRow></>}
        </>}
        {draft.kind === 'python' && <>
          <FieldRow label={t('itsm.integration.pythonFile')}><Upload accept=".py" showUploadList={false} beforeUpload={async file => { try { patchConfig({ script: await readPythonFile(file, t), filename: file.name }); } catch (error) { notifyError(error); } return false; }}><Button icon={<UploadOutlined />}>{t('itsm.integration.uploadPython')}</Button></Upload><span className="ml-3 text-[var(--color-text-3)]">{draft.config.filename} · UTF-8 / 100KB</span></FieldRow>
          <FieldRow label={t('itsm.integration.script')} align="start"><Input.TextArea aria-label={t('itsm.integration.pythonScript')} className="font-mono" rows={12} value={draft.config.script} onChange={event => patchConfig({ script: event.target.value })} /></FieldRow>
        </>}
        {draft.kind === 'todo' && <>
          <FieldRow label={t('itsm.integration.receiveAddress')}><Input aria-label={t('itsm.integration.todoReceiveAddress')} value={draft.config.url} placeholder="https://example.com/todo/events" onChange={event => patchConfig({ url: event.target.value })} /></FieldRow>
          <FieldRow label={t('itsm.integration.bearerToken')}><Input.Password aria-label={t('itsm.integration.todoToken')} autoComplete="new-password" value={draft.config.token} placeholder={tokenHint || t('itsm.integration.todoTokenHint')} onChange={e => patchConfig({ token: e.target.value })} /></FieldRow>
        </>}
      </div>;

  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4" aria-busy={editorLoading || undefined}>
    {contextHolder}
    {!recordsRoute && <><ItsmListToolbar leading={<ItsmListTabs activeKey={kind} onChange={value => {setKind(value as IntegrationTab);sessionStorage.setItem('itsm:integration:kind',value);}} items={[
      { key: 'api', label: <Space><ApiOutlined />{t('itsm.integration.apiTab')}</Space> },
      { key: 'python', label: <Space><CodeOutlined />{t('itsm.integration.pythonTab')}</Space> },
      { key: 'job', label: <Space><ClusterOutlined aria-hidden="true" />{t('itsm.integration.jobTab')}</Space> },
      { key: 'todo', label: <Space><InboxOutlined />{t('itsm.integration.todoTab')}</Space> },
    ]} />} search={{value: keyword, onChange: value=>{setKeyword(value);sessionStorage.setItem('itsm:integration:search',value);}, label: kind === 'job' ? t('itsm.integration.searchJobs') : t('itsm.integration.searchIntegrations'), placeholder: t('itsm.admin.searchName')}} actions={<>
{kind === 'api' && <Button href="/system-manager/settings/openapi-docs" target="_blank">{t('itsm.integration.platformApiDocs')}</Button>}
{kind === 'job' && <><Button href="/job/template/script-library" target="_blank" rel="noopener noreferrer">{t('itsm.integration.scriptLibrary')}</Button><Button href="/job/execution/job-record" target="_blank" rel="noopener noreferrer">{t('itsm.integration.executionRecords')}</Button></>}
{kind !== 'job' && permissions.can_add && <ItsmCreateButton onClick={openCreate}>{t('itsm.common.create')}</ItsmCreateButton>}
</>} />
    {listNote && <Alert className={`mb-3 shrink-0 ${usageNoteClass}`} type="info" showIcon message={listNote.message} description={listNote.description} />}
    {kind === 'job' ? <JobCatalog keyword={keyword} /> : <CustomTable fill storageKey="itsm:integration:position" queryKey={`${kind}:${keyword}`} rowKey="id" dataSource={items.filter(item => item.kind === kind && `${item.name} ${item.config.path || ''}`.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[
      { title: t('itsm.portal.name'), dataIndex: 'name', key: 'name', width: 160, render: (value: string, item: IntegrationItem) => <ItsmListEntry onClick={() => openEditor(item.id)}>{value}</ItsmListEntry> },
      { title: kind === 'api' ? t('itsm.integration.endpointAddress') : kind === 'python' ? t('itsm.integration.file') : t('itsm.integration.receiveAddress'), key: 'target', render: (_: unknown, item: IntegrationItem) => {
        if (item.config.path) return <span className="font-mono text-xs">{item.config.method} {item.config.path}</span>;
        const target = item.config.filename || item.config.url;
        return target || <span className="text-[var(--color-text-4)]">—</span>;
      } },
      { title: t('itsm.admin.state'), key: 'enabled', width: 116, lockWidth: true, render: (_: unknown, item: IntegrationItem) => <Tag bordered={false} color={item.is_enabled ? 'green' : 'default'}>{item.is_enabled ? t('itsm.admin.enabled') : t('itsm.integration.disabled')}</Tag> },
      { title: t('itsm.integration.maintainer'), dataIndex: 'updated_by', key: 'owner', width: 160, lockWidth: true, render: (value: string) => <UserNames names={value ? [value] : []} /> },
      { fixed: 'right' as const, width: 200, title: t('itsm.common.action'), key: 'actions', render: (_: unknown, item: IntegrationItem) => <ItsmRowActions items={[{key: 'action-0', label: permissions.can_edit ? t('itsm.integration.configure') : t('itsm.integration.view'), kind: 'configure' as const, onClick: () => openEditor(item.id)},
        {key: 'action-1', label: permissions.can_edit ? t('itsm.integration.debugAndRecords') : t('itsm.integration.records'), kind: 'history' as const, onClick: () => router.push(`/itsp/form/integrations/${item.id}/records`)}]} /> },
    ]} />}
    </>}
    {recordsRoute && <>
      <div className="mb-4 flex shrink-0 items-center justify-between border-b border-[var(--color-border)] pb-3">
        <div className="flex items-center gap-3"><ItsmBackButton label={t('itsm.integration.backToList')} disabled={busy} onClick={()=>leave(()=>router.push('/itsp/form/integrations'))} /><span className="text-base font-semibold">{selected?.name || t('itsm.integration.debugAndRecords')}</span></div>
        <Button disabled={busy || !selected} onClick={() => selected && openEditor(selected.id)}>{permissions.can_edit ? t('itsm.integration.configure') : t('itsm.integration.view')}</Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
      {pageError && <Alert type="error" message={pageError} />}
      {!selected && !pageError && <div role="status" aria-busy="true" aria-label={t('itsm.integration.loading')} className="mx-auto flex max-w-6xl flex-col gap-6 py-3">
        {Array.from({ length: 5 }, (_, index) => <div key={index} aria-hidden="true" className="flex flex-col gap-2">
          <div className="h-4 w-16 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />
          <div className="h-8 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />
        </div>)}
      </div>}
        {selected && <section aria-label={t('itsm.integration.debugAndRecords')}>
      <Tabs items={[
        { key: 'debug', label: t('itsm.integration.onlineDebug'), children: <div className="flex flex-col gap-3">
          <Input.TextArea aria-label={t('itsm.integration.debugParameters')} value={input} onChange={event => setInput(event.target.value)} rows={9} className="font-mono" />
          <div><Button type="primary" aria-label={t('itsm.integration.runTest')} icon={<PlayCircleOutlined />} loading={busy} disabled={!permissions.can_edit || !selected?.is_enabled} onClick={() => void test()}>{t('itsm.integration.runTest')}</Button><span className="ml-3 text-xs text-[var(--color-text-3)]">{t('itsm.integration.runTestHint')}</span></div>
          {result && <><Alert showIcon type={result.status === 'done' ? 'success' : 'error'} message={`${statusLabel(result.status, t)} · ${result.duration_ms} ms${result.code ? ` · ${result.code}` : ''}`} /><pre className="max-h-72 overflow-auto rounded bg-[var(--color-fill-2)] p-3 text-xs">{JSON.stringify(result.output, null, 2)}</pre></>}
        </div> },
        { key: 'runs', label: t('itsm.integration.executionRecords'), children: <>{historyControls('run').filter}<CustomTable loading={historyLoading} serverPagination={historyControls('run').pagination} rowKey="id" dataSource={selected?.runs || []} columns={[
          { title: t('itsm.integration.time'), dataIndex: 'created_at', key: 'time' }, { title: t('itsm.integration.operator'), dataIndex: 'created_by', key: 'user' },
          { title: t('itsm.integration.recordStatus'), key: 'status', render: (_: unknown, row: { status: string; code: string }) => `${statusLabel(row.status, t)} ${row.code}` }, { title: t('itsm.integration.durationMs'), dataIndex: 'duration_ms', key: 'duration' },
        ]} /></> },
        ...(selected?.kind === 'todo' ? [{ key: 'deliveries', label: t('itsm.integration.todoDeliveries'), children: <>{historyControls('delivery').filter}<CustomTable<NonNullable<IntegrationItem['deliveries']>[number]> loading={historyLoading} serverPagination={historyControls('delivery').pagination} rowKey="id" dataSource={selected.deliveries || []} columns={[
          { title: t('itsm.integration.task'), dataIndex: 'task_id', key: 'task', fixed: 'left' as const, width: 160 }, { title: t('itsm.integration.recordStatus'), key: 'status', render: (_: unknown, row: { status: string; code: string }) => `${statusLabel(row.status, t)} ${row.code}` },
          { title: t('itsm.integration.eventId'), key: 'event', render: (_, row) => <Typography.Text copyable={{ text: row.event_key }}>{row.event_key.slice(0, 12)}…</Typography.Text> },
          { title: t('itsm.integration.attempts'), dataIndex: 'attempts', key: 'attempts' },
          { fixed: 'right' as const, width: 420, title: t('itsm.common.action'), key: 'action', render: (_, row) => deliveryActions(row) },
        ]} /></> }] : []),
      ]} />
    </section>}
      </div>
    </>}
    <ItsmDrawer key={baseline || 'integration-editor'} formValue={draft} title={draft?.id ? (draft.name || t('itsm.integration.configTitle')) : (!draft ? t('itsm.integration.configTitle') : t('itsm.integration.newIntegration'))} open={Boolean(draft) || Boolean(pageError && !recordsRoute)} width={draft?.kind === 'todo' ? 640 : 960} onCancel={closeEditor} onOk={draft ? () => save() : undefined} confirmLoading={busy} okButtonProps={{ disabled: !draft || (draft.id ? !permissions.can_edit : !permissions.can_add) }} destroyOnHidden>
      {!recordsRoute && pageError && <Alert className="mb-4" type="error" message={pageError} />}
      {configForm}
    </ItsmDrawer>
  </div>;
}
