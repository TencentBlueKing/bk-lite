'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError, ItsmInputError } from '@/app/itsm/components/error-feedback';

import { ItsmListToolbar, ItsmListTabs, ItsmCreateButton, ItsmRowActions } from '@/app/itsm/components/list-controls';

import { Alert, Button, Popconfirm, Tooltip, message } from 'antd';
import { ImportDialog } from '../components/import-dialog';
import { EyeOutlined, PlayCircleOutlined } from '@ant-design/icons';
import { ItsmDrawer as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import { useTranslation } from '@/utils/i18n';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import CustomTable, { itsmTableEmpty } from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../api/useItsmApi';
import type { WorkflowListItem } from '../types';
import { getItsmInlineError } from '../components/error-feedback';

interface Version { id: number; version_no: number; is_current: boolean; is_published: boolean; ticket_count: number }
interface ListResult { items?: WorkflowListItem[]; can_add?: boolean; can_edit?: boolean; can_publish?: boolean }

type WorkflowTagTone = 'published' | 'active' | 'draft' | 'muted';

const workflowTagClass: Record<WorkflowTagTone, string> = {
  published: 'bg-[var(--color-primary-bg)] text-[var(--color-text-1)]',
  active: 'bg-[color-mix(in_srgb,var(--color-success)_12%,transparent)] text-[var(--color-success)]',
  draft: 'bg-[color-mix(in_srgb,var(--color-warning)_16%,transparent)] text-[var(--color-warning)]',
  muted: 'bg-[var(--color-fill-1)] text-[var(--color-text-3)]',
};

function WorkflowStateTag({ tone, children }: { tone: WorkflowTagTone; children: ReactNode }) {
  return <span data-tone={tone} className={`inline-flex max-w-full items-center truncate rounded px-1.5 text-xs leading-5 ${workflowTagClass[tone]}`}>{children}</span>;
}

export default function WorkflowListPage() {
  const api = useItsmApi();
  const router = useRouter();
  const { t } = useTranslation();
  const requestId = useRef(0);
  const [data, setData] = useState<ListResult>({});
  const [loadError, setLoadError] = useState('');
  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState('all');
  const [versions, setVersions] = useState<Version[]>([]);
  const [selected, setSelected] = useState<WorkflowListItem | null>(null);
  const [versionLoading, setVersionLoading] = useState(false);
  const [versionError, setVersionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [switching, setSwitching] = useState<number>();
  const report = (error: unknown) => showItsmError(error, t('itsm.common.operationFailed'), message.error);
  const load = useCallback(async () => {
    setLoadError('');
    try { setData(await api.listWorkflows(true) as ListResult); }
    catch (error) { setLoadError(getItsmInlineError(error, t('itsm.ticket.loadFailed')) || ''); }
  }, [api.listWorkflows, t]);
  useEffect(() => { if (api.ready) void load(); }, [api.ready, load]);
  const loadVersions = async (record: WorkflowListItem) => {
    const token = ++requestId.current;
    setSelected(record); setVersions([]); setVersionError(''); setVersionLoading(true);
    try {
      const result = await api.listWorkflowVersions(record.id) as {items?: Version[]};
      if (token === requestId.current) setVersions(result.items || []);
    } catch (error) { if (token === requestId.current) setVersionError(getItsmInlineError(error, t('itsm.ticket.loadFailed')) || ''); }
    finally { if (token === requestId.current) setVersionLoading(false); }
  };
  const create = async () => {
    setBusy(true);
    try { const created = await api.createWorkflow({name:t('itsm.admin.newWorkflow'),key:`flow_${Date.now()}`}) as {id:number}; router.push(`/itsp/workflow/designer/${created.id}`); }
    catch(error) { report(error); } finally { setBusy(false); }
  };
  const importFile = async (file: File) => {
    setBusy(true);
    try {
      if (file.size > 5 * 1024 * 1024) throw new ItsmInputError(t('itsm.admin.workflowFileTooLarge'));
      const parsed: unknown = JSON.parse(await file.text());
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new ItsmInputError(t('itsm.admin.invalidWorkflowFile'));
      const bundle = parsed as Record<string, unknown>;
      await api.importWorkflow(bundle.design ? bundle : {design:bundle});
      await load(); message.success(t('itsm.admin.imported')); return true;
    } catch (error) { report(error); return false; } finally { setBusy(false); }
  };
  const exportFile = async (record: WorkflowListItem) => {
    try {
      const result = await api.exportWorkflow(record.id);
      const url = URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
      const link = document.createElement('a'); link.href=url; link.download=`${record.key}.json`; link.click(); URL.revokeObjectURL(url);
    } catch(error) { report(error); }
  };
  const enable = async (version: Version) => {
    if (!selected) return;
    const record = selected; const token = requestId.current; setSwitching(version.id);
    try { await api.enableWorkflowVersion(record.id,version.id); message.success(t('itsm.admin.versionEnabled')); await load(); if (requestId.current === token) await loadVersions(record); }
    catch(error) { report(error); } finally { setSwitching(undefined); }
  };
  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    {loadError && <Alert type="error" showIcon className="mb-3 shrink-0" message={loadError} action={<Button onClick={() => void load()}>{t('itsm.common.retry')}</Button>} />}
    <ItsmListToolbar leading={<ItsmListTabs activeKey={status} onChange={setStatus} items={[
      {key:'all',label:t('itsm.admin.allWorkflows')}, {key:'published',label:t('itsm.admin.publishedWorkflows')}, {key:'unpublished',label:t('itsm.admin.unpublishedWorkflows')},
    ]} />} search={{value: keyword, onChange: setKeyword, label: t('itsm.admin.searchWorkflow'), placeholder: t('itsm.admin.searchName')}} actions={<>
{data.can_add && <>
  <ImportDialog accept=".json,application/json" onImport={importFile} />
  <ItsmCreateButton aria-label={t('itsm.admin.newWorkflow')} loading={busy} onClick={() => void create()} />
</>}
</>} />
    <CustomTable fill queryKey={`${status}:${keyword}`} rowKey="id" dataSource={(data.items || []).filter(item=>(status === 'all' || (status === 'published' ? !!item.current_version_id : !item.current_version_id)) && `${item.name} ${item.key}`.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[
      {title:t('itsm.admin.workflow'),dataIndex:'name',key:'name',ellipsis:true,render:(value:string,row:WorkflowListItem)=><ItsmListEntry allowed={Boolean(data.can_edit)} href={`/itsp/workflow/designer/${row.id}`}>{value}</ItsmListEntry>},
      {title:t('itsm.admin.key'),dataIndex:'key',key:'key',ellipsis:true,width:'34%'},
      {title:t('itsm.admin.latestPublishedVersion'),key:'published_version',width:136,render:(_,row:WorkflowListItem)=>row.published_version_no
        ? <WorkflowStateTag tone="published">{`V${row.published_version_no} ${t('itsm.design.publishedTag')}`}</WorkflowStateTag>
        : <WorkflowStateTag tone="muted">{t('itsm.admin.unpublished')}</WorkflowStateTag>},
      {title:t('itsm.admin.currentPreviewVersion'),key:'preview_version',width:136,render:(_,row:WorkflowListItem)=>{
        if (row.draft_version_no) return <WorkflowStateTag tone="draft">{`V${row.draft_version_no} ${t('itsm.design.draft')}`}</WorkflowStateTag>;
        if (row.current_version_id) return <WorkflowStateTag tone="active">{`V${row.current_version_no} ${t('itsm.design.active')}`}</WorkflowStateTag>;
        if (row.published_version_no) return <WorkflowStateTag tone="published">{`V${row.published_version_no} ${t('itsm.design.publishedTag')}`}</WorkflowStateTag>;
        return <WorkflowStateTag tone="muted">{t('itsm.admin.noDesignVersion')}</WorkflowStateTag>;
      }},
      {title:t('itsm.common.action'),key:'action',fixed:'right',width:220,render:(_,row:WorkflowListItem)=><ItsmRowActions items={[
        {key:'design',label:t('itsm.admin.design'),kind:'edit',hidden:!data.can_edit,onClick:()=>router.push(`/itsp/workflow/designer/${row.id}`)},
        {key:'versions',label:t('itsm.admin.versions'),kind:'history',onClick:()=>void loadVersions(row)},
        {key:'export',label:t('itsm.admin.export'),kind:'export',more:true,onClick:()=>void exportFile(row)},
      ]} />}

    ]} />
    <OperateModal fill title={`${selected?.name || ''} · ${t('itsm.admin.versions')}`} width={760} open={!!selected} footer={null} onCancel={()=>{requestId.current++;setSelected(null);}}>
      <Alert type="info" showIcon className="mb-4 shrink-0" message={t('itsm.admin.workflowVersionHint')} />
      {versionError ? <Alert type="error" message={versionError} action={<Button onClick={()=>selected && void loadVersions(selected)}>{t('itsm.common.retry')}</Button>} /> : versionLoading ? <div role="status" aria-busy="true" aria-label={t('itsm.admin.loadingVersions')} className="flex min-h-0 flex-1 flex-col gap-2">
        <div aria-hidden="true" className="h-8 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />
        {Array.from({ length: 4 }, (_, index) => <div key={index} aria-hidden="true" className="h-10 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />)}
      </div> : <div className="min-h-0 flex-1"><CustomTable<Version> fill rowKey="id" size="small" dataSource={versions} locale={{emptyText: itsmTableEmpty(t('itsm.admin.noVersion'))}} columns={[
        {title:t('itsm.admin.version'),dataIndex:'version_no',render:value=>`V${value}`},
        {title:t('itsm.admin.state'),render:(_,row)=><WorkflowStateTag tone={row.is_current?'active':row.is_published?'muted':'draft'}>{row.is_current?t('itsm.admin.currentVersion'):row.is_published?t('itsm.admin.historicalVersion'):t('itsm.design.draft')}</WorkflowStateTag>},
        {title:t('itsm.admin.ticketCount'),dataIndex:'ticket_count'},
        {title:t('itsm.common.action'),render:(_,row)=><div className="flex items-center gap-1">
          {row.is_published && data.can_edit && <Tooltip title={t('itsm.admin.viewVersion')}><Button type="text" icon={<EyeOutlined />} aria-label={t('itsm.admin.viewVersion')} onClick={()=>router.push(`/itsp/workflow/designer/${selected?.id}?version=${row.version_no}`)} /></Tooltip>}
          {row.is_published && !row.is_current && data.can_publish && <Popconfirm title={t('itsm.admin.enableVersionConfirm', undefined, { version: String(row.version_no) })} description={t('itsm.admin.enableVersionHint')} okText={t('itsm.admin.enable')} cancelText={t('itsm.common.cancel')} onConfirm={()=>enable(row)}><Tooltip title={t('itsm.admin.enableVersion')}><Button type="text" icon={<PlayCircleOutlined />} loading={switching===row.id} disabled={switching!==undefined} aria-label={t('itsm.admin.enableVersion')} /></Tooltip></Popconfirm>}
        </div>}
      ]} /></div>}
    </OperateModal>
  </div>;
}
