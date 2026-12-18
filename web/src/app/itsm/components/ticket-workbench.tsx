'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { StatusChip } from '@/app/itsm/components/status-chip';
import { getItsmInlineError, showItsmError } from './error-feedback';
import { ItsmModal as Modal } from '@/app/itsm/components/interaction-surfaces';

import { useCallback, useEffect, useId, useRef, useState } from 'react';
import type { Key, ReactNode } from 'react';
import dayjs from 'dayjs';
import ToolbarSplitShell from '@/components/toolbar-split-shell';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { Alert, App, Button, Checkbox, DatePicker, Dropdown, Input, Popconfirm, Popover, Tooltip, Select, Table, Tabs, Tag } from 'antd';
import type { TableColumnsType } from 'antd';
import { CloseOutlined, DownOutlined, DownloadOutlined, FilterOutlined, HistoryOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import CustomTable from '@/components/custom-table';
import { itsmTableEmpty } from './itsm-list-table';
import { UserNames } from './user-names';
import { UserSelector } from './user-selector';
import { TicketTagSelector } from './ticket-tag-selector';
import { TicketFormFilters, completeFormConditions } from './ticket-form-filters';
import { TicketExportDialog } from './ticket-export-dialog';
import { TicketExportHistory } from './ticket-export-history';
import { readTicketListView, rememberTicketListView } from './ticket-list-view';
import { ItsmCreateButton } from './list-controls';
import { QuickSubmitModal } from './quick-submit-modal';
import { useItsmApi } from '../api/useItsmApi';
import type { TicketCenterFilters as Filters, TicketListItem } from '../types';

const DEFAULT_COLUMNS = ['sn', 'title', 'status', 'creator', 'node', 'created_at'];
const FIELD_LABEL_KEYS: Record<string, string> = {
  sn: 'itsm.ticket.sn', title: 'itsm.ticket.title', status: 'itsm.ticket.status', creator: 'itsm.ticket.creator',
  node: 'itsm.ticket.node', assignees: 'itsm.ticketCenter.currentAssignees', workflow: 'itsm.ticket.flow',
  created_at: 'itsm.ticketCenter.createdAt', updated_at: 'itsm.ticketCenter.updatedAt', priority: 'itsm.ticket.priority',
  sla: 'itsm.ticketCenter.slaDue',
};
const STATUS_OPTIONS = [
  { value: 'new', labelKey: 'itsm.ticket.statusNew', color: 'processing' }, { value: 'processing', labelKey: 'itsm.ticket.statusProcessing', color: 'warning' },
  { value: 'suspended', labelKey: 'itsm.ticket.statusSuspended', color: 'purple' }, { value: 'finished', labelKey: 'itsm.ticket.statusFinished', color: 'success' },
  { value: 'terminated', labelKey: 'itsm.ticket.statusTerminated', color: 'error' }, { value: 'cancelled', labelKey: 'itsm.ticket.statusCancelled', color: 'default' },
];
const GROUPS = [
  { key: 'all', labelKey: 'itsm.ticket.all' }, { key: 'mine', labelKey: 'itsm.ticket.mine' },
  { key: 'created', labelKey: 'itsm.ticketCenter.createdByMe' }, { key: 'following', labelKey: 'itsm.ticketCenter.following' },
  { key: 'history', labelKey: 'itsm.ticketCenter.history' },
];
const ACTIONS = [
  { value: 'follow', labelKey: 'itsm.ticket.follow' }, { value: 'unfollow', labelKey: 'itsm.ticket.unfollow' },
  { value: 'submit', labelKey: 'itsm.action.submit' }, { value: 'approve', labelKey: 'itsm.action.approve' },
  { value: 'reject', labelKey: 'itsm.ticketAction.reject' }, { value: 'claim', labelKey: 'itsm.action.claim' },
  { value: 'urge', labelKey: 'itsm.ticket.urge' }, { value: 'suspend', labelKey: 'itsm.ticket.suspend' },
  { value: 'resume', labelKey: 'itsm.ticket.resume' },
];
const EMPTY: Filters = { q: '', status: '', creator: '', priority: '', tag: '', created_after: '', created_before: '', tab: 'all', ordering: '-created_at', workflow_id: '', form_filters: [] };
interface SavedView { id: number; name: string; filters: Partial<Filters> }
interface Settings { columns: string[]; views: SavedView[] }
interface BatchResult { id: number; ok: boolean; error?: string }
interface BatchOptions {
  actions: string[];
  reason: string;
  required_opinion_actions?: string[];
}
const pulse = 'animate-neutral-pulse motion-reduce:animate-none rounded-md bg-[var(--color-fill-1)]';

function TicketCenterShell({ children }: { children: ReactNode }) {
  return <div className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">{children}</div>;
}

function TicketCenterSkeleton({ label }: { label: string }) {
  return <div role="status" aria-busy="true" aria-label={label} className="flex min-h-0 flex-1 flex-col">
    <div aria-hidden="true" className={`mb-3 h-8 w-72 ${pulse}`} />
    <div aria-hidden="true" className="mb-4 flex justify-end gap-2">
      <div className={`h-8 w-40 ${pulse}`} />
      <div className={`h-8 w-60 ${pulse}`} />
      <div className={`h-8 w-16 ${pulse}`} />
    </div>
    <div aria-hidden="true" className={`min-h-40 flex-1 ${pulse}`} />
  </div>;
}

export function TicketWorkbench({ initialTab = 'all', initialStatus = '', restoreView = false }: { initialTab?: string; initialStatus?: string; restoreView?: boolean }) {
  const api = useItsmApi();
  const { t } = useTranslation();
  const { message } = App.useApp();
  const statuses = STATUS_OPTIONS.map(({ labelKey, ...status }) => ({ ...status, label: t(labelKey) }));
  const groups = GROUPS.map(({ labelKey, ...group }) => ({ ...group, label: t(labelKey) }));
  const actions = ACTIONS.map(({ labelKey, ...item }) => ({ ...item, label: t(labelKey) }));
  const [columns, setColumns] = useState(DEFAULT_COLUMNS);
  const [columnDraft, setColumnDraft] = useState(DEFAULT_COLUMNS);
  const [views, setViews] = useState<SavedView[]>([]);
  const [settingsReady, setSettingsReady] = useState(false);
  const [settingsError, setSettingsError] = useState('');
  const [tab, setTab] = useState(initialTab);
  const [query, setQuery] = useState<Filters>({ ...EMPTY, tab: initialTab, status: initialStatus });
  const [draft, setDraft] = useState<Filters>({ ...EMPTY, tab: initialTab, status: initialStatus });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [viewReady, setViewReady] = useState(false);
  const tableContainer = useRef<HTMLDivElement>(null);
  const restoredScroll = useRef<{ top: number; left: number } | null>(null);
  const [total, setTotal] = useState(0);
  const [canExport, setCanExport] = useState(false);
  const [canApply, setCanApply] = useState(false);
  const [quickSubmitOpen, setQuickSubmitOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportHistoryOpen, setExportHistoryOpen] = useState(false);
  const [items, setItems] = useState<TicketListItem[]>([]);
  const [batchAvailability, setBatchAvailability] = useState<{ selection: Key[]; options: BatchOptions }>();
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState<Key[]>([]);
  const [columnOpen, setColumnOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  const [groupOpen, setGroupOpen] = useState(false);
  const [groupName, setGroupName] = useState('');
  const [groupFilters, setGroupFilters] = useState<Filters>({ ...EMPTY, tab: initialTab });
  const [saving, setSaving] = useState(false);
  const [action, setAction] = useState('follow');
  const [batchOpen, setBatchOpen] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const batchLock = useRef(false);
  const [opinion, setOpinion] = useState('');
  const batchOpinionId = useId();
  const [results, setResults] = useState<BatchResult[] | null>(null);
  const [batchNames, setBatchNames] = useState<Record<number, string>>({});
  const availability = batchAvailability?.selection === selected ? batchAvailability.options : undefined;
  const batchOptions = availability?.actions ?? [];
  const optionsLoading = selected.length > 0 && !availability;
  const opinionRequired = availability?.required_opinion_actions?.includes(action) ?? false;
  const batchActionAvailable = selected.length > 0 && !optionsLoading && batchOptions.length > 0;
  const canConfirmBatch = batchActionAvailable && (!opinionRequired || Boolean(opinion.trim()));

  useEffect(() => {
    const view = readTicketListView(restoreView);
    if (view) {
      setTab(view.tab);
      setQuery(view.query);
      setDraft(view.draft);
      setPage(view.page);
      setPageSize(view.pageSize);
      restoredScroll.current = { top: view.scrollTop, left: view.scrollLeft };
    }
    setViewReady(true);
  }, [restoreView]);

  const saveReturnView = () => {
    const body = tableContainer.current?.querySelector('.ant-table-body');
    rememberTicketListView({
      tab, query, draft, page, pageSize, scrollTop: body?.scrollTop ?? 0, scrollLeft: body?.scrollLeft ?? 0,
    });
  };

  const loadSettings = useCallback(async () => {
    try {
      const value = await api.centerSettings() as Settings;
      setColumns(value.columns); setViews(value.views); setSettingsReady(true); setSettingsError('');
    } catch (error) { setSettingsError(getItsmInlineError(error, t('itsm.common.operationFailed')) || ''); }
  }, [api.centerSettings, t]);
  useEffect(() => { if (api.ready) void loadSettings(); }, [api.ready, loadSettings]);
  useEffect(() => {
    if (!api.ready || !settingsReady || !viewReady) return;
    let active = true;
    setLoading(true); setLoadError('');
    void api.listTickets({ ...query, fields: columns.join(','), page, page_size: pageSize }).then((value) => {
      if (!active) return;
      const result = value as { items: TicketListItem[]; count: number; can_export: boolean; can_apply: boolean };
      setItems(result.items); setTotal(result.count); setCanExport(result.can_export === true);
      setCanApply(result.can_apply === true);
      if (!result.can_apply) setQuickSubmitOpen(false);
    }).catch((error: unknown) => { if (active) { setLoadError(getItsmInlineError(error, t('itsm.common.operationFailed')) || ''); setItems([]); setTotal(0); } }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [api.ready, api.listTickets, settingsReady, viewReady, query, columns, page, pageSize, refresh]);

  useEffect(() => {
    const scroll = restoredScroll.current;
    if (!scroll || loading || !items.length) return;
    const body = tableContainer.current?.querySelector('.ant-table-body');
    if (body) {
      body.scrollTop = scroll.top;
      body.scrollLeft = scroll.left;
      restoredScroll.current = null;
    }
  }, [items, loading]);

  useEffect(() => {
    if (!selected.length) return;
    let active = true;
    void api.batchOptions(selected.map(Number)).then(value => {
      if (!active) return;
      const options = value as BatchOptions;
      setBatchAvailability({ selection: selected, options });
      setAction(current => options.actions.includes(current) ? current : options.actions[0] || '');
    }).catch((error: unknown) => {
      if (active) setBatchAvailability({ selection: selected, options: { actions: [], reason: getItsmInlineError(error, t('itsm.common.operationFailed')) || '' } });
    });
    return () => { active = false; };
  }, [selected, api.batchOptions]);

  const apply = (next: Filters) => { setQuery({ ...next }); setDraft(next); setPage(1); setSelected([]); };
  const applyDraft = () => {
    if (!completeFormConditions(draft.form_filters)) {
      setFilterOpen(true);
      message.warning(t('itsm.ticketCenter.completeFormFilters'));
      return;
    }
    apply({ ...draft, q: draft.q.trim() });
    setFilterOpen(false);
  };
  const resetDraft = () => {
    apply({ ...EMPTY, ...(views.find(view => `view:${view.id}` === tab)?.filters || { tab: query.tab }) });
    setFilterOpen(false);
  };
  const switchTab = (key: string) => {
    const saved = views.find(view => `view:${view.id}` === key);
    setTab(key); apply(saved ? { ...EMPTY, ...saved.filters } : { ...EMPTY, tab: key });
  };
  const saveColumns = async (value: string[] | null) => {
    setSaving(true);
    try {
      const result = await api.saveTicketColumns(value) as { columns: string[] };
      setColumns(result.columns); setColumnOpen(false); setSelected([]);
    } catch (error) { showItsmError(error, t('itsm.common.operationFailed'), message.error); } finally { setSaving(false); }
  };
  const saveGroup = async () => {
    setSaving(true);
    try {
      const saved = await api.saveTicketGroup(groupName.trim(), { ...groupFilters }) as SavedView;
      setViews(current => [...current, saved]); setTab(`view:${saved.id}`); apply({ ...EMPTY, ...saved.filters }); setGroupOpen(false); setGroupName('');
    } catch (error) { showItsmError(error, t('itsm.common.operationFailed'), message.error); } finally { setSaving(false); }
  };
  const deleteGroup = async (id: number) => {
    try {
      await api.deleteTicketGroup(id); setViews(current => current.filter(view => view.id !== id));
      if (tab === `view:${id}`) { setTab('all'); apply(EMPTY); }
    } catch (error) { showItsmError(error, t('itsm.common.operationFailed'), message.error); }
  };
  const openBatch = (next: string) => {
    setAction(next);
    setOpinion('');
    setResults(null);
    setBatchNames(Object.fromEntries(items.map(item => [item.id, `${item.sn} · ${item.title}`])));
    setBatchOpen(true);
  };
  const runBatch = async () => {
    if (batchLock.current || !canConfirmBatch) return;
    batchLock.current = true; setBatchBusy(true);
    try {
      const result = await api.batchTickets(selected.map(Number), action, opinion.trim()) as { items: BatchResult[] };
      setResults(result.items); setSelected([]); setRefresh(value => value + 1);
    } catch (error) { showItsmError(error, t('itsm.common.operationFailed'), message.error); } finally { batchLock.current = false; setBatchBusy(false); }
  };

  const sortable = new Set(['sn', 'title', 'status', 'creator', 'created_at', 'updated_at']);
  const tableColumns: TableColumnsType<TicketListItem> = columns.map(key => ({
    title: FIELD_LABEL_KEYS[key] ? t(FIELD_LABEL_KEYS[key]) : key, key, dataIndex: key, width: key === 'title' ? 260 : key === 'sn' ? 230 : key.endsWith('_at') ? 180 : 150,
    ...(key === 'sn' ? { fixed: 'left' as const } : {}),
    className: key.endsWith('_at') || key === 'sla' ? 'tabular-nums' : undefined,
    sorter: sortable.has(key), sortOrder: query.ordering.replace('-', '') === key ? query.ordering.startsWith('-') ? 'descend' : 'ascend' : null,
    render: (value: unknown, record: TicketListItem) => {
      if (key === 'sn') return <ItsmListEntry href={`/itsp/tickets/${record.id}?from=tickets`} onNavigate={saveReturnView}>{String(value || '--')}</ItsmListEntry>;
      if (key === 'title') return <EllipsisWithTooltip text={String(value || '--')} />;
      if (key === 'status') { const status = statuses.find(item => item.value === value); const label = status?.label || String(value || '--'); return label === '--' ? label : <StatusChip status={label} color={status?.color} />; }
      if (key === 'creator') return <UserNames names={typeof value === 'string' && value ? [value] : []} />;
      if (key === 'node') return <EllipsisWithTooltip text={[...new Map((record.tasks ?? []).map(task => [task.node_id || task.node_name, task.node_name || task.node_id])).values()].filter(Boolean).join('、') || '--'} />;
      if (key === 'assignees') return <UserNames names={[...new Set((record.tasks ?? []).flatMap(task => task.assignee ? [task.assignee] : []))]} />;
      if (key.endsWith('_at')) return value ? dayjs(String(value)).format('YYYY-MM-DD HH:mm') : '--';
      if (key === 'sla') return record.sla_due_at ? <Tag bordered={false} color={record.sla_breached ? 'error' : 'default'}>{dayjs(record.sla_due_at).format('MM-DD HH:mm')}{record.sla_breached ? ` ${t('itsm.ticket.overdue')}` : ''}</Tag> : '--';
      return <EllipsisWithTooltip text={String(value || '--')} />;
    },
  }));

  if (settingsError) return <TicketCenterShell><Alert showIcon type="error" message={settingsError} action={<Button onClick={() => void loadSettings()}>{t('itsm.common.retry')}</Button>} /></TicketCenterShell>;
  if (!settingsReady) return <TicketCenterShell><TicketCenterSkeleton label={t('itsm.ticketCenter.loading')} /></TicketCenterShell>;
  return <TicketCenterShell>
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
    <Tabs type="line" className="shrink-0 [&_.ant-tabs-content-holder]:!hidden [&_.ant-tabs-nav]:!mb-3 [&_.ant-tabs-nav]:!bg-transparent [&_.ant-tabs-tab]:!bg-transparent" tabBarExtraContent={<Tooltip title={t('itsm.ticketCenter.saveCurrentGroup')}><Button type="text" aria-label={t('itsm.ticketCenter.saveAsGroup')} icon={<PlusOutlined />} onClick={() => { setGroupName(''); setGroupFilters({ ...draft }); setGroupOpen(true); }} /></Tooltip>} activeKey={tab} onChange={switchTab} items={[
      ...groups,
      ...views.map(view => ({ key: `view:${view.id}`, label: <span className="group/view inline-flex max-w-40 items-center"><span className="truncate">{view.name}</span><Popconfirm title={t('itsm.ticketCenter.deleteGroupConfirm', undefined, { name: view.name })} description={t('itsm.ticketCenter.deleteGroupDescription')} onConfirm={event => { event?.stopPropagation(); return deleteGroup(view.id); }} onCancel={event => event?.stopPropagation()}><Button type="text" size="small" className="!ml-0 !h-4 !w-0 !min-w-0 shrink-0 !overflow-hidden !p-0 text-[var(--color-text-3)] opacity-0 transition-all group-hover/view:!ml-1 group-hover/view:!w-4 group-hover/view:opacity-100 group-focus-within/view:!ml-1 group-focus-within/view:!w-4 group-focus-within/view:opacity-100 [&_.anticon]:!text-xs" aria-label={t('itsm.ticketCenter.deleteGroup', undefined, { name: view.name })} icon={<CloseOutlined />} onClick={event => event.stopPropagation()} /></Popconfirm></span> })),
    ]} />
    <ToolbarSplitShell className="shrink-0" trailing={<>
        <Select aria-label={t('itsm.ticketCenter.filterStatus')} mode="multiple" maxTagCount="responsive" className="w-40" allowClear placeholder={t('itsm.ticketCenter.allStatuses')} options={statuses} value={draft.status ? draft.status.split(',') : []} onChange={value => setDraft({ ...draft, status: value.join(',') })} />
        <Input aria-label={t('itsm.ticketCenter.ticketKeywords')} placeholder={t('itsm.ticketCenter.ticketKeywordsPlaceholder')} className="!w-60" allowClear value={draft.q} onChange={event => setDraft({ ...draft, q: event.target.value })} onPressEnter={applyDraft} />
        <Popover trigger="click" placement="bottomRight" open={filterOpen} onOpenChange={setFilterOpen} title={t('itsm.ticketCenter.moreFilters')} styles={{ body: { padding: 24 } }} classNames={{ body: '[&_.ant-popover-title]:!mb-4' }} content={<div className="grid max-h-[65vh] w-[min(500px,calc(100vw-48px))] grid-cols-2 gap-3 overflow-auto pr-1 text-xs">
          <label className="flex flex-col gap-1 text-xs text-[var(--color-text-2)]">{t('itsm.ticket.creator')}<UserSelector ariaLabel={t('itsm.ticketCenter.filterCreator')} multiple={false} allowClear placeholder={t('itsm.ticketCenter.searchCreator')} value={draft.creator ? [draft.creator] : []} onChange={value => setDraft({ ...draft, creator: value[0] || '' })} /></label>
          <label className="flex flex-col gap-1 text-xs text-[var(--color-text-2)]">{t('itsm.ticket.tag')}<TicketTagSelector value={draft.tag} onChange={tag => setDraft({ ...draft, tag })} /></label>
          <label className="flex flex-col gap-1 text-xs text-[var(--color-text-2)]">{t('itsm.ticket.priority')}<Input aria-label={t('itsm.ticketCenter.filterPriority')} allowClear placeholder={t('itsm.ticket.priority')} value={draft.priority} onChange={event => setDraft({ ...draft, priority: event.target.value })} /></label>
          <label className="col-span-2 flex flex-col gap-1 text-xs text-[var(--color-text-2)]">{t('itsm.ticketCenter.createdAt')}<DatePicker.RangePicker value={draft.created_after && draft.created_before ? [dayjs(draft.created_after), dayjs(draft.created_before)] : null} onChange={value => setDraft({ ...draft, created_after: value?.[0]?.format('YYYY-MM-DD') || '', created_before: value?.[1]?.format('YYYY-MM-DD') || '' })} /></label>
          <TicketFormFilters filters={draft} active={filterOpen} onChange={setDraft} />
          <Button className="col-span-2 mt-3" type="primary" disabled={!completeFormConditions(draft.form_filters)} onClick={applyDraft}>{t('itsm.ticketCenter.applyFilters')}</Button>
        </div>}><Button aria-label={t('itsm.ticketCenter.moreFilters')} icon={<FilterOutlined />} type={draft.creator || draft.tag || draft.priority || draft.created_after || draft.created_before || draft.workflow_id ? 'primary' : 'default'}>{t('itsm.ticketCenter.filter')}</Button></Popover>
        <Button onClick={applyDraft}>{t('itsm.common.search')}</Button>
        <Button onClick={resetDraft}>{t('itsm.ticketCenter.reset')}</Button>
        <Tooltip title={t('itsm.ticketCenter.refreshList')}><Button aria-label={t('itsm.ticketCenter.refreshList')} icon={<ReloadOutlined />} onClick={() => { setSelected([]); setRefresh(value => value + 1); }} /></Tooltip>
      {canExport && <>
        <Button aria-label={t('itsm.ticketCenter.export')} icon={<DownloadOutlined />} disabled={loading || total === 0} onClick={() => setExportOpen(true)}>{t('itsm.ticketCenter.export')}</Button>
        <Tooltip title={t('itsm.ticketCenter.exportHistory')}><Button aria-label={t('itsm.ticketCenter.exportHistory')} icon={<HistoryOutlined />} onClick={() => setExportHistoryOpen(true)} /></Tooltip>
      </>}
      <Dropdown trigger={['click']} disabled={loading || !batchActionAvailable} menu={{ items: actions.filter(item => batchOptions.includes(item.value)).map(item => ({ key: item.value, label: item.label, danger: item.value === 'reject', onClick: () => openBatch(item.value) })) }}>
        <Button disabled={loading || !batchActionAvailable} aria-label={t('itsm.ticketCenter.batchActions')} className="cursor-pointer">{t('itsm.ticketCenter.batchActions')} <DownOutlined /></Button>
      </Dropdown>
      {canApply && <ItsmCreateButton onClick={() => setQuickSubmitOpen(true)}>{t('itsm.quickSubmit.title')}</ItsmCreateButton>}
    </>} />
    {selected.length > 0 && availability?.reason ? <Alert className="mb-3 shrink-0" showIcon type="warning" message={availability.reason} /> : null}
    {loadError ? <Alert className="mb-3 shrink-0" showIcon type="error" message={loadError} action={<Button onClick={() => setRefresh(value => value + 1)}>{t('itsm.common.retry')}</Button>} /> : null}
    <div ref={tableContainer} className="relative min-h-0 flex-1 overflow-hidden [&_.ant-table-body]:overflow-y-auto [&_.ant-table-column-sorters]:!justify-start [&_.ant-table-column-title]:!flex-none">
    <CustomTable<TicketListItem> rowKey="id" loading={loading} dataSource={items} columns={tableColumns}
      onSettingClick={() => { setColumnDraft(columns); setColumnOpen(true); }} settingLabel={t('itsm.ticketCenter.displayFields')}
      rowSelection={{ fixed: 'left', selectedRowKeys: selected, onChange: keys => { if (keys.length > 50) message.warning(t('itsm.ticketCenter.maxSelection')); setSelected(keys.slice(0, 50)); }, preserveSelectedRowKeys: false, getCheckboxProps: () => ({ disabled: loading }) }}
      pagination={{ current: page, pageSize, total, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100], onChange: (next, size) => { setPage(size === pageSize ? next : 1); setPageSize(size); setSelected([]); } }}
      onChange={(_pagination, _filters, sort, extra) => { if (extra.action === 'sort') { const value = Array.isArray(sort) ? sort[0] : sort; apply({ ...query, ordering: value.order ? `${value.order === 'descend' ? '-' : ''}${String(value.columnKey)}` : '-created_at' }); } }}
      locale={{ emptyText: itsmTableEmpty(t('itsm.ticketCenter.emptySearch')) }} />
    </div>
    <Modal confirmLoading={saving} formValue={columnDraft} title={t('itsm.ticketCenter.customizeFields')} open={columnOpen} onCancel={() => !saving && setColumnOpen(false)} footer={<div className="flex justify-end gap-2"><Button disabled={saving} onClick={() => void saveColumns(null)}>{t('itsm.ticketCenter.restoreDefaults')}</Button><Button type="primary" loading={saving} onClick={() => void saveColumns(columnDraft)}>{t('itsm.ticketCenter.saveConfiguration')}</Button></div>}>
      <p className="mb-4 text-sm text-[var(--color-text-3)]">{t('itsm.ticketCenter.customizeFieldsHint')}</p>
      <Checkbox.Group className="grid grid-cols-2 gap-3" value={columnDraft} options={Object.keys(FIELD_LABEL_KEYS).map(value => ({ value, label: t(FIELD_LABEL_KEYS[value]), disabled: ['sn', 'title'].includes(value) }))} onChange={value => setColumnDraft(value as string[])} />
    </Modal>
    <Modal formValue={{groupName,groupFilters}} title={t('itsm.ticketCenter.newGroup')} width={600} open={groupOpen} onCancel={() => !saving && setGroupOpen(false)} onOk={() => void saveGroup()} confirmLoading={saving} okText={t('itsm.ticketCenter.saveGroup')} okButtonProps={{ disabled: !groupName.trim() || !completeFormConditions(groupFilters.form_filters) }}>
      <p className="mb-4 text-sm text-[var(--color-text-3)]">{t('itsm.ticketCenter.groupDescription')}</p>
      <div className="grid grid-cols-2 gap-4">
        <label className="col-span-2 flex flex-col gap-1">{t('itsm.ticketCenter.groupName')}<Input aria-label={t('itsm.ticketCenter.groupName')} placeholder={t('itsm.ticketCenter.groupNamePlaceholder')} value={groupName} maxLength={40} onChange={event => setGroupName(event.target.value)} /></label>
        <label className="flex flex-col gap-1">{t('itsm.ticketCenter.ticketScope')}<Select aria-label={t('itsm.ticketCenter.ticketScope')} value={groupFilters.tab} options={groups.map(group => ({ value: group.key, label: group.label }))} onChange={value => setGroupFilters({ ...groupFilters, tab: value })} /></label>
        <label className="flex flex-col gap-1">{t('itsm.ticket.status')}<Select aria-label={t('itsm.ticketCenter.groupStatus')} mode="multiple" allowClear placeholder={t('itsm.ticketCenter.allStatuses')} options={statuses} value={groupFilters.status ? groupFilters.status.split(',') : []} onChange={value => setGroupFilters({ ...groupFilters, status: value.join(',') })} /></label>
        <label className="col-span-2 flex flex-col gap-1">{t('itsm.ticketCenter.keyword')}<Input aria-label={t('itsm.ticketCenter.groupKeywords')} allowClear placeholder={t('itsm.ticketCenter.partialNumberOrTitle')} value={groupFilters.q} onChange={event => setGroupFilters({ ...groupFilters, q: event.target.value })} /></label>
        <label className="flex flex-col gap-1">{t('itsm.ticket.creator')}<UserSelector ariaLabel={t('itsm.ticketCenter.groupCreator')} multiple={false} allowClear value={groupFilters.creator ? [groupFilters.creator] : []} onChange={value => setGroupFilters({ ...groupFilters, creator: value[0] || '' })} /></label>
        <label className="flex flex-col gap-1">{t('itsm.ticket.tag')}<TicketTagSelector value={groupFilters.tag} onChange={value => setGroupFilters({ ...groupFilters, tag: value })} /></label>
        <label className="flex flex-col gap-1">{t('itsm.ticket.priority')}<Input aria-label={t('itsm.ticketCenter.groupPriority')} allowClear value={groupFilters.priority} onChange={event => setGroupFilters({ ...groupFilters, priority: event.target.value })} /></label>
        <label className="col-span-2 flex flex-col gap-1">{t('itsm.ticketCenter.createdAt')}<DatePicker.RangePicker value={groupFilters.created_after && groupFilters.created_before ? [dayjs(groupFilters.created_after), dayjs(groupFilters.created_before)] : null} onChange={value => setGroupFilters({ ...groupFilters, created_after: value?.[0]?.format('YYYY-MM-DD') || '', created_before: value?.[1]?.format('YYYY-MM-DD') || '' })} /></label>
        <TicketFormFilters filters={groupFilters} active={groupOpen} onChange={setGroupFilters} />
      </div>
    </Modal>
    {exportOpen && <TicketExportDialog filters={query} selected={selected.map(Number)} total={total}
      onClose={() => setExportOpen(false)} onSubmitted={() => {
        setExportOpen(false);
        setExportHistoryOpen(true);
        message.success(t('itsm.ticketCenter.exportSubmitted'));
      }} />}
    {exportHistoryOpen && <TicketExportHistory onClose={() => setExportHistoryOpen(false)} />}
    {canApply && quickSubmitOpen && <QuickSubmitModal onClose={() => setQuickSubmitOpen(false)} onNavigate={saveReturnView} />}
    <Modal confirmLoading={batchBusy} formValue={results ? undefined : opinion} title={results ? t('itsm.ticketCenter.batchResult') : t('itsm.ticketCenter.batchActionTitle', undefined, { action: actions.find(item => item.value === action)?.label || t('itsm.ticketCenter.handle') })} open={batchOpen} closable={!batchBusy} maskClosable={!batchBusy} onCancel={() => !batchBusy && setBatchOpen(false)} footer={results ? <Button onClick={() => setBatchOpen(false)}>{t('itsm.ticketCenter.close')}</Button> : <Button type="primary" danger={action === 'reject'} loading={batchBusy} disabled={!canConfirmBatch} onClick={() => void runBatch()}>{t('itsm.ticketCenter.confirmExecute')}</Button>}>
      {results ? <><Alert className="mb-3" type={results.every(item => item.ok) ? 'success' : 'warning'} message={t('itsm.ticketCenter.batchSummary', undefined, { succeeded: results.filter(item => item.ok).length, failed: results.filter(item => !item.ok).length })} /><Table size="small" rowKey="id" pagination={false} dataSource={results} columns={[{ title: t('itsm.ticketCenter.ticket'), render: (_value, record: BatchResult) => batchNames[record.id] || record.id }, { title: t('itsm.ticketCenter.result'), render: (_value, record: BatchResult) => record.ok ? <Tag bordered={false} color="success">{t('itsm.ticketCenter.success')}</Tag> : record.error }]} /></> : <><div className="mb-3 max-h-36 overflow-auto text-sm">{selected.map(id => <div key={id} className="py-1">{batchNames[Number(id)]}</div>)}</div>{!['follow', 'unfollow'].includes(action) ? <div className="flex flex-col gap-2">
        <label htmlFor={batchOpinionId}>{t('itsm.ticketCenter.batchOpinion')}{opinionRequired && <span className="text-[var(--color-text-3)]">{t('itsm.ticketCenter.required')}</span>}</label>
        <Input.TextArea id={batchOpinionId} aria-label={t('itsm.ticketCenter.batchOpinion')} required={opinionRequired} placeholder={opinionRequired ? t('itsm.ticketCenter.enterOpinion') : t('itsm.ticketCenter.enterOpinionOptional')}
          maxLength={1000} rows={3} value={opinion} onChange={event => setOpinion(event.target.value)} />
      </div> : null}</>}
    </Modal>
    </div>
  </TicketCenterShell>;
}
