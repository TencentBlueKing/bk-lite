'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmListTabs, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { useRouter } from 'next/navigation';
import { usePageLeave } from '../../components/interaction-surfaces';
import { ItsmBackButton } from '@/app/itsm/components/back-button';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiOutlined, ClusterOutlined, CheckCircleOutlined, CodeOutlined, InboxOutlined, PlayCircleOutlined, UploadOutlined } from '@ant-design/icons';
import { Alert, Button, Checkbox, Input, Select, Space, Spin, Switch, Tabs, Tag, Typography, Upload, message as antdMessage } from 'antd';
import CustomTable from '../../components/itsm-list-table';
import { JobCatalog } from './job-catalog';
import { FieldRow } from '../../components/field-row';
import { useItsmApi } from '../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import OpenApiDocsDetail from '@/app/system-manager/(pages)/settings/openapi-docs/OpenApiDocsDetail';
import { flattenOpenApiCatalog, generateSamplePayload } from '@/app/system-manager/utils/openapiDocs';
import type { OpenAPIDocsCatalog } from '@/app/system-manager/api/settings';
import { parseInputs, PYTHON_EXAMPLE, readPythonFile, type IntegrationItem, type IntegrationKind, type IntegrationResult } from './helpers';

type IntegrationTab = IntegrationKind | 'job';
interface ActionReference { source: 'workflow' | 'form'; owner_id: number; owner_name: string; version_no: number; published: boolean; location: string; binding: string; can_open: boolean }

const statuses: Record<string, string> = { running: '执行中', pending: '待投递', failed: '失败', unknown: '待核对', done: '成功', superseded: '已被新状态替代' };

export default function IntegrationWorkspace({ integrationId, mode = "configure" }: { integrationId?: string; mode?: string }) {
  const { t } = useTranslation();
  const router = useRouter();
  const [baseline,setBaseline]=useState('');
  const [pageError,setPageError]=useState('');
  const api = useItsmApi();
  const [message, contextHolder] = antdMessage.useMessage();
  const notifyError = useCallback((error: unknown) => { void showItsmError(error, '操作失败', message.error); }, [message]);
  const [items, setItems] = useState<IntegrationItem[]>([]);
  const [catalog, setCatalog] = useState<OpenAPIDocsCatalog>();
  const [kind, setKind] = useState<IntegrationTab>('api');
  useEffect(()=>{const saved=sessionStorage.getItem('itsm:integration:kind');if(saved && ['api','python','job','todo'].includes(saved))setKind(saved as IntegrationTab);setKeyword(sessionStorage.getItem('itsm:integration:search')||'');},[]);
  const [keyword, setKeyword] = useState('');
  const [permissions, setPermissions] = useState({ can_add: false, can_edit: false });
  const [draft, setDraft] = useState<IntegrationItem>();
  const [selected, setSelected] = useState<IntegrationItem>();
  const [references, setReferences] = useState<{ items: ActionReference[]; count: number; hidden_count: number }>();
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
      filter: <Select aria-label="记录状态" className="mb-3 min-w-32" value={historyQuery[`${kind}_status`] || ''} onChange={value => change(1, pageSize, value)}
        options={[{value:'',label:'全部状态'}, ...Object.entries(statuses).filter(([value]) => kind === 'delivery' || ['done','failed','running'].includes(value)).map(([value,label])=>({value,label}))]} />,
    };
  };
  const [input, setInput] = useState('{}');
  const [result, setResult] = useState<IntegrationResult>();
  const [busy, setBusy] = useState(false);
  const leave=usePageLeave(!!draft && JSON.stringify(draft)!==baseline);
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
    if (!api.ready || mode !== 'configure' || draft?.kind !== 'api') return;
    let live = true;
    void api.integrationCatalog().then(value => { if (live) setCatalog(value as OpenAPIDocsCatalog); }).catch(error => { if (live) notifyError(error); });
    return () => { live = false; };
  }, [api.ready, api.integrationCatalog, mode, draft?.kind, notifyError]);

  const tokenHint = draft?.has_token && (draft.config.url === savedUrl ? '已配置，留空保留' : '接收地址已更改，请重新填写令牌');
  const patchConfig = (value: IntegrationItem['config']) => setDraft(current => current ? { ...current, config: { ...current.config, ...value } } : current);
  const save = async () => {
    if (!draft?.name.trim()) { message.warning('请输入集成名称'); return; }
    setBusy(true);
    try {
      const saved = await api.saveIntegration({ name: draft.name.trim(), kind: draft.kind, config: draft.config, is_enabled: draft.is_enabled }, draft.id || undefined);
      const updated = saved as IntegrationItem;
      setSavedUrl(updated.config?.url); setDraft(updated); setBaseline(JSON.stringify(updated)); await load(); message.success('已保存');
      if (!draft.id) router.replace(`/itsm/form/integrations/${(saved as {id:number}).id}/configure`);
    } catch (error) { notifyError(error); } finally { setBusy(false); }
  };
  useEffect(()=>{
    if (!api.ready || !integrationId) return;
    let live=true;
    setDraft(undefined);setSelected(undefined);setReferences(undefined);setPageError('');setHistoryQuery({});setHistoryLoading(false);
    if (integrationId.startsWith('new-')) {
      const newKind=integrationId.slice(4) as IntegrationKind;
      if (!['api','python','todo'].includes(newKind)) {setPageError('未知集成类型');return;}
      const initial={id:0,name:'',kind:newKind,is_enabled:true,updated_by:'',config:newKind==='python'?{script:PYTHON_EXAMPLE,filename:'transform.py'}:{}};
      setDraft(initial);setBaseline(JSON.stringify(initial));
    } else {
      void api.getIntegration(Number(integrationId)).then(async value=>{
        if (!live) return;
        const detail=value as IntegrationItem;
        if (mode==='references') {
          setSelected(detail);
          const result = await api.integrationReferences(detail.id) as { items: ActionReference[]; count: number; hidden_count: number };
          if (live) setReferences(result);
        } else if (mode==='records') {
          setSelected(detail);setResult(undefined);
          const catalog=detail.kind === 'api' && detail.config.transport !== 'external' ? await api.integrationCatalog() as OpenAPIDocsCatalog : { services: [] };
          if(!live)return;
          const definition=flattenOpenApiCatalog(catalog).find(row=>row.path===`/openapi/v1/${detail.config.path}` && row.method===detail.config.method);
          const sample=detail.kind==='python'?{rows:[{amount:100}],params:{rate:2}}:detail.kind==='todo'?{event:'test',event_id:crypto.randomUUID(),title:'待办对接测试',assignees:[]}:generateSamplePayload(detail.config.transport==='external'?detail.config.request_schema:definition?.requestSchema)||{};
          setInput(JSON.stringify(sample,null,2));
        }
        else {setDraft(detail);setSavedUrl(detail.config.url);setBaseline(JSON.stringify(detail));}
      }).catch(error=>{if(live)setPageError(error instanceof Error?error.message:'加载失败');});
    }
    return ()=>{live=false;historyRequest.current++;};
  },[api.ready,integrationId,mode,api.getIntegration,api.integrationCatalog,api.integrationReferences]);
  const test = async () => {
    if (!selected) return;
    setBusy(true); setResult(undefined);
    try { setResult(await api.testIntegration(selected.id, parseInputs(input)) as IntegrationResult); await refreshHistory(selected.id, historyQuery); }
    catch (error) { notifyError(error); } finally { setBusy(false); }
  };

  const deliveryActions = (row: NonNullable<IntegrationItem['deliveries']>[number]) => {
    if (!selected?.is_enabled || !permissions.can_edit) return null;
    const update = (request: Promise<unknown>) => {
      void request.then(() => refreshHistory(selected.id, historyQuery)).catch(notifyError);
    };
    if (row.status === 'unknown') return <ItsmRowActions items={[
      { key: 'received', label: '已核对，接收方已收到', icon: <CheckCircleOutlined />, onClick: () => update(api.reconcileDelivery(selected.id, row.id, row.attempts, true)) },
      { key: 'retry', label: '已核对，接收方未收到，重新投递', kind: 'retry', onClick: () => update(api.reconcileDelivery(selected.id, row.id, row.attempts, false)) },
    ]} />;
    if (row.status === 'failed') return <ItsmRowActions items={[
      { key: 'retry', label: '重试', kind: 'retry', onClick: () => update(api.retryDelivery(selected.id, row.id)) },
    ]} />;
    return null;
  };

  return <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-4">
    {contextHolder}
    {!integrationId && <><div className="mb-4"><h1 className="text-lg font-semibold">{t('itsm.integration.catalogTitle')}</h1><p className="mt-1 text-sm text-[var(--color-text-3)]">{t('itsm.integration.catalogHint')}</p></div><ItsmListToolbar leading={<ItsmListTabs activeKey={kind} onChange={value => {setKind(value as IntegrationTab);sessionStorage.setItem('itsm:integration:kind',value);}} items={[
      { key: 'api', label: <Space><ApiOutlined />API 集成</Space> },
      { key: 'python', label: <Space><CodeOutlined />Python 脚本</Space> },
      { key: 'job', label: <Space><ClusterOutlined aria-hidden="true" />作业平台</Space> },
      { key: 'todo', label: <Space><InboxOutlined />待办对接</Space> },
    ]} />} search={{value: keyword, onChange: value=>{setKeyword(value);sessionStorage.setItem('itsm:integration:search',value);}, label: kind === 'job' ? '搜索作业' : '搜索集成', placeholder: '搜索名称或标识'}} actions={<>
{kind === 'api' && <Button href="/system-manager/settings/openapi-docs" target="_blank">平台 API 文档</Button>}
{kind === 'job' && <><Button href="/job/template/script-library" target="_blank" rel="noopener noreferrer">脚本库</Button><Button href="/job/execution/job-record" target="_blank" rel="noopener noreferrer">执行记录</Button></>}
{kind !== 'job' && permissions.can_add && <ItsmCreateButton onClick={() => router.push(`/itsm/form/integrations/new-${kind}/configure`)}>新建</ItsmCreateButton>}
</>} />
    {kind === 'job' ? <JobCatalog keyword={keyword} /> : <CustomTable storageKey="itsm:integration:position" queryKey={`${kind}:${keyword}`} rowKey="id" dataSource={items.filter(item => item.kind === kind && `${item.name} ${item.config.path || ''}`.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[
      { title: '名称', dataIndex: 'name', key: 'name', render: (value: string, item: IntegrationItem) => <ItsmListEntry href={`/itsm/form/integrations/${item.id}/configure`}>{value}</ItsmListEntry> },
      { title: kind === 'api' ? '接口地址' : kind === 'python' ? '文件' : '接收地址', key: 'target', render: (_: unknown, item: IntegrationItem) => item.config.path ? <span className="font-mono text-xs">{item.config.method} {item.config.path}</span> : item.config.filename || item.config.url },
      { title: '状态', key: 'enabled', render: (_: unknown, item: IntegrationItem) => <Tag color={item.is_enabled ? 'green' : 'default'}>{item.is_enabled ? '启用' : '停用'}</Tag> },
      { title: '维护人', dataIndex: 'updated_by', key: 'owner' },
      { fixed: 'right' as const, width: 120, title: '操作', key: 'actions', render: (_: unknown, item: IntegrationItem) => <ItsmRowActions items={[{key: 'action-0', label: permissions.can_edit ? '配置' : '查看', kind: 'configure' as const, onClick: () => router.push(`/itsm/form/integrations/${item.id}/configure`)},
        {key: 'action-2', label: t('itsm.integration.references'), kind: 'reference' as const, onClick: () => router.push(`/itsm/form/integrations/${item.id}/references`)},
        {key: 'action-1', label: permissions.can_edit ? '调试 / 记录' : '记录', kind: 'history' as const, onClick: () => router.push(`/itsm/form/integrations/${item.id}/records`)}]} /> },
    ]} />}
    </>}
    {integrationId && <>
      <div className="sticky top-0 z-10 mb-4 flex items-center justify-between border-b border-[var(--color-border)] bg-[var(--color-bg)] pb-3">
        <div className="flex items-center gap-3"><ItsmBackButton label="返回集成列表" disabled={busy} onClick={()=>leave(()=>router.push('/itsm/form/integrations'))} /><span className="text-base font-semibold">{draft?.name || selected?.name || (integrationId.startsWith('new-')?'新建集成':'集成配置')}</span></div>
        <Space>{!integrationId.startsWith('new-') && <>
          {mode !== 'configure' && <Button disabled={busy} onClick={()=>router.push(`/itsm/form/integrations/${integrationId}/configure`)}>配置</Button>}
          {mode !== 'records' && <Button disabled={busy} onClick={()=>leave(()=>router.push(`/itsm/form/integrations/${integrationId}/records`))}>调试与记录</Button>}
          {mode !== 'references' && <Button disabled={busy} onClick={()=>leave(()=>router.push(`/itsm/form/integrations/${integrationId}/references`))}>{t('itsm.integration.references')}</Button>}
        </>}
        {draft && <Button type="primary" loading={busy} disabled={draft.id ? !permissions.can_edit : !permissions.can_add} onClick={()=>void save()}>保存</Button>}</Space>
      </div>
      {pageError && <Alert type="error" message={pageError} />}
      {!draft && !selected && !pageError && <div className="flex min-h-48 items-center justify-center"><Spin tip="加载集成"><div className="h-16 w-40" /></Spin></div>}
      <section aria-label="集成配置" className="mx-auto max-w-6xl">
      {draft && <div className="flex flex-col gap-4 py-3">
        <FieldRow label="名称"><Input aria-label="集成名称" value={draft.name} onChange={event => setDraft({ ...draft, name: event.target.value })} maxLength={128} /></FieldRow>
        {draft.id > 0 && <FieldRow label="启用"><Switch checked={draft.is_enabled} onChange={is_enabled => setDraft({ ...draft, is_enabled })} /></FieldRow>}
        {draft.kind === 'api' && <>
          <FieldRow label="API 来源"><Select aria-label="API 来源" className="w-full" value={draft.config.transport || 'gateway'} options={[{value: 'gateway', label: '平台网关'}, {value: 'external', label: '外部 API'}]} onChange={transport => setDraft({ ...draft, config: transport === 'external' ? { transport, method: 'GET', url: '', request_schema: { type: 'object', properties: {} } } : { transport } })} /></FieldRow>
          {draft.config.transport === 'external' ? <>
            <FieldRow label="请求地址"><Input aria-label="外部 API 地址" value={draft.config.url} placeholder="https://api.example.com/items" onChange={e => patchConfig({ url: e.target.value })} /></FieldRow>
            <FieldRow label="请求方法"><Select aria-label="请求方法" className="w-full" value={draft.config.method || 'GET'} options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map(value => ({value, label: value}))} onChange={method => patchConfig({method})} /></FieldRow>
            <FieldRow label="Bearer Token"><Input.Password aria-label="外部 API 认证令牌" autoComplete="new-password" value={draft.config.token} placeholder={tokenHint || '可选；令牌加密保存'} onChange={e => patchConfig({token:e.target.value})} /></FieldRow>
            <FieldRow label="输入参数" align="start"><div className="flex w-full flex-col gap-2">
              {Object.entries(draft.config.request_schema?.properties || {}).map(([name, spec], index) => <div className="grid grid-cols-[1fr_110px_70px_1fr_90px] items-center gap-2" key={name}>
                <Input aria-label={`外部参数${index + 1}名称`} defaultValue={name} placeholder="参数名称" onBlur={e => { const next = e.target.value.trim(); if (next && next !== name && !(next in (draft.config.request_schema?.properties || {}))) patchConfig({request_schema: { ...draft.config.request_schema, required: (draft.config.request_schema?.required || []).map(k => k === name ? next : k), properties: Object.fromEntries(Object.entries(draft.config.request_schema?.properties || {}).map(([k,v]) => [k === name ? next : k,v])) }}); }} />
                <Select aria-label={`外部参数${index + 1}类型`} value={spec.type} options={['string','integer','number','boolean','array','object'].map(value => ({value,label: value}))} onChange={type => patchConfig({request_schema:{...draft.config.request_schema,properties:{...draft.config.request_schema?.properties,[name]:{...spec,type}}}})} />
                <Checkbox aria-label={`外部参数${index + 1}必填`} checked={draft.config.request_schema?.required?.includes(name)} onChange={e => patchConfig({request_schema: {...draft.config.request_schema, required: e.target.checked ? [...(draft.config.request_schema?.required || []), name] : (draft.config.request_schema?.required || []).filter(k => k !== name)}})}>必填</Checkbox>
                <Input aria-label={`外部参数${index + 1}说明`} placeholder="参数说明" value={spec.description} onChange={e => patchConfig({request_schema:{...draft.config.request_schema,properties:{...draft.config.request_schema?.properties,[name]:{...spec,description:e.target.value}}}})} />
                <Button onClick={() => patchConfig({request_schema:{...draft.config.request_schema,required:(draft.config.request_schema?.required || []).filter(k => k !== name),properties:Object.fromEntries(Object.entries(draft.config.request_schema?.properties || {}).filter(([k]) => k !== name))}})}>删除参数</Button>
              </div>)}
              <Button onClick={() => { const properties = draft.config.request_schema?.properties || {}; let n=1; while (`param_${n}` in properties) n++; patchConfig({request_schema:{...draft.config.request_schema,properties:{...properties,[`param_${n}`]:{type:'string'}}}}); }}>添加输入参数</Button>
            </div></FieldRow>
            <Alert type="info" showIcon message="外部接口须返回 JSON" description="GET 参数放在查询字符串，其他方法发送 JSON。保存后可在线调试，并在字段中选择此接口；字段只允许 GET 查询，流程 API 节点可使用其他方法。访问地址遵循平台网络白名单。" />
          </> : <><FieldRow label="平台接口"><Select className="w-full" aria-label="平台接口" showSearch optionFilterProp="label" placeholder="选择平台已注册的 API" value={endpoint?.key} options={endpoints.map(row => ({ value: row.key, label: `${row.method} ${row.path} · ${row.summary || row.service}` }))} onChange={key => { const row = endpoints.find(item => item.key === key); if (row) patchConfig({ method: row.method, path: row.path.replace('/openapi/v1/', '') }); }} /></FieldRow>
          <FieldRow label="接口文档" align="start"><div className="flex min-w-0 flex-col gap-3">
            {endpoint && <OpenApiDocsDetail embedded selectedRow={endpoint} activeTab={docTab} onTabChange={setDocTab} />}
            <span className="text-xs text-[var(--color-text-3)]">接口定义、参数与权限来自平台 API 文档；在线调试会真实调用接口。</span>
          </div></FieldRow></>}
        </>}
        {draft.kind === 'python' && <>
          <FieldRow label="Python 文件"><Upload accept=".py" showUploadList={false} beforeUpload={async file => { try { patchConfig({ script: await readPythonFile(file), filename: file.name }); } catch (error) { notifyError(error); } return false; }}><Button icon={<UploadOutlined />}>上传 .py</Button></Upload><span className="ml-3 text-[var(--color-text-3)]">{draft.config.filename} · UTF-8 / 100KB</span></FieldRow>
          <FieldRow label="脚本" align="start"><Input.TextArea aria-label="Python 脚本" className="font-mono" rows={12} value={draft.config.script} onChange={event => patchConfig({ script: event.target.value })} /></FieldRow>
          <Alert type="info" showIcon message="复用平台隔离执行器" description="定义 transform(rows, params)，返回对象数组。可使用 json、math、datetime、collections；不支持文件系统或网络访问，执行超时会终止。" />
        </>}
        {draft.kind === 'todo' && <>
          <FieldRow label="接收地址"><Input aria-label="待办接收地址" value={draft.config.url} placeholder="https://example.com/todo/events" onChange={event => patchConfig({ url: event.target.value })} /></FieldRow>
          <FieldRow label="Bearer Token"><Input.Password aria-label="待办认证令牌" autoComplete="new-password" value={draft.config.token} placeholder={tokenHint || '接收方要求认证时填写'} onChange={event => patchConfig({ token: event.target.value })} /></FieldRow>
          <Alert type="info" showIcon message="推送 ITSM 待办到外部系统" description="同步 create / update / close 事件、处理人和工单链接。接收方按 task_id 更新待办、使用 event_id 去重，并返回 2xx；失败可在记录中重试。测试工单不会向外推送。" />
        </>}
      </div>}
    </section>
    {mode === 'references' && selected && !references && !pageError && <div className="flex min-h-48 items-center justify-center"><Spin tip={t('itsm.integration.references')}><div className="h-16 w-40" /></Spin></div>}
    {mode === 'references' && selected && references && <section aria-label={t('itsm.integration.referencesTitle')} className="mx-auto max-w-6xl">
      <Alert type="info" showIcon className="mb-4" message={t('itsm.integration.referencesCount', undefined, { count: references?.count ?? 0 })}
        description={t('itsm.integration.referencesHint')} />
      {references?.hidden_count ? <Alert type="warning" showIcon className="mb-4" message={t('itsm.integration.hiddenReferences', undefined, { count: references.hidden_count })} /> : null}
      <CustomTable rowKey={row => `${row.source}-${row.owner_id}-${row.version_no}-${row.binding}-${row.location}`} dataSource={references?.items || []} columns={[
        { title: t('itsm.integration.type'), key: 'source', render: (_: unknown, row: ActionReference) => t(`itsm.integration.${row.source}`) },
        { title: t('itsm.integration.name'), key: 'name', render: (_: unknown, row: ActionReference) => <ItsmListEntry allowed={row.can_open} href={row.source === 'workflow' ? `/itsm/workflow/designer/${row.owner_id}` : `/itsm/form/designer/${row.owner_id}`}>{row.owner_name}</ItsmListEntry> },
        { title: t('itsm.integration.version'), key: 'version', render: (_: unknown, row: ActionReference) => t('itsm.integration.versionValue', undefined, { version: row.version_no, status: t(`itsm.integration.${row.published ? 'published' : 'draft'}`) }) },
        { title: t('itsm.integration.location'), dataIndex: 'location', key: 'location' },
        { title: t('itsm.integration.purpose'), key: 'binding', render: (_: unknown, row: ActionReference) => t(`itsm.integration.${row.binding}`) },
      ]} />
    </section>}
    {mode === 'records' && selected && <section aria-label="调试与记录">
      <Tabs items={[
        { key: 'debug', label: '在线调试', children: <div className="flex flex-col gap-3">
          <Input.TextArea aria-label="调试参数" value={input} onChange={event => setInput(event.target.value)} rows={9} className="font-mono" />
          <div><Button type="primary" aria-label="执行测试" icon={<PlayCircleOutlined />} loading={busy} disabled={!permissions.can_edit || !selected?.is_enabled} onClick={() => void test()}>执行测试</Button><span className="ml-3 text-xs text-[var(--color-text-3)]">使用当前用户权限执行；API 与待办测试会产生真实请求。</span></div>
          {result && <><Alert showIcon type={result.status === 'done' ? 'success' : 'error'} message={`${statuses[result.status]} · ${result.duration_ms} ms${result.code ? ` · ${result.code}` : ''}`} /><pre className="max-h-72 overflow-auto rounded bg-[var(--color-fill-2)] p-3 text-xs">{JSON.stringify(result.output, null, 2)}</pre></>}
        </div> },
        { key: 'runs', label: '执行记录', children: <>{historyControls('run').filter}<CustomTable loading={historyLoading} serverPagination={historyControls('run').pagination} rowKey="id" dataSource={selected?.runs || []} columns={[
          { title: '时间', dataIndex: 'created_at', key: 'time' }, { title: '操作者', dataIndex: 'created_by', key: 'user' },
          { title: '状态', key: 'status', render: (_: unknown, row: { status: string; code: string }) => `${statuses[row.status] || row.status} ${row.code}` }, { title: '耗时（ms）', dataIndex: 'duration_ms', key: 'duration' },
        ]} /></> },
        ...(selected?.kind === 'todo' ? [{ key: 'deliveries', label: '待办投递', children: <>{historyControls('delivery').filter}<CustomTable<NonNullable<IntegrationItem['deliveries']>[number]> loading={historyLoading} serverPagination={historyControls('delivery').pagination} rowKey="id" dataSource={selected.deliveries || []} columns={[
          { title: '任务', dataIndex: 'task_id', key: 'task' }, { title: '状态', key: 'status', render: (_: unknown, row: { status: string; code: string }) => `${statuses[row.status] || row.status} ${row.code}` },
          { title: '事件标识', key: 'event', render: (_, row) => <Typography.Text copyable={{ text: row.event_key }}>{row.event_key.slice(0, 12)}…</Typography.Text> },
          { title: '次数', dataIndex: 'attempts', key: 'attempts' },
          { fixed: 'right' as const, width: 120, title: '操作', key: 'action', render: (_, row) => deliveryActions(row) },
        ]} /></> }] : []),
      ]} />
    </section>}
    </>}
  </div>;
}
