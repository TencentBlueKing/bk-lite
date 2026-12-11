'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Alert, Button, Input, Popconfirm, Select, Switch, Tooltip, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { UserSelector } from '../../components/user-selector';
import { ItsmDrawer as OperateModal, ItsmModal } from '@/app/itsm/components/interaction-surfaces';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { FieldRow } from '../../components/field-row';
import type { WorkflowListItem } from '../../types';

interface CatalogItem {
  id: number;
  name: string;
  parent_id: number | null;
}

interface ServiceItem {
  id: number;
  name: string;
  catalog_id: number | null;
  workflow_id: number;
  workflow_name?: string;
  description: string;
  is_hot: boolean;
  is_enabled: boolean;
  visibility: string;
  visible_users: string[];
  visible_groups: number[];
  handler_group: number | null;
  requires_handler_group: boolean;
}

interface GroupOption {
  id: number;
  name: string;
}

export default function ServiceManagePage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [catalogs, setCatalogs] = useState<CatalogItem[]>([]);
  const [services, setServices] = useState<ServiceItem[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowListItem[]>([]);
  const [catalogId, setCatalogId] = useState<number | null>(null);
  const [keyword, setKeyword] = useState('');
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [editingCatalog, setEditingCatalog] = useState<CatalogItem | null>(null);
  const [catalogName, setCatalogName] = useState('');
  const [parentId, setParentId] = useState<number | undefined>();
  const [serviceOpen, setServiceOpen] = useState(false);
  const [editingService, setEditingService] = useState<ServiceItem | null>(null);
  const [serviceName, setServiceName] = useState('');
  const [serviceCatalogId, setServiceCatalogId] = useState<number | undefined>();
  const [workflowId, setWorkflowId] = useState<number | undefined>();
  const [catalogError, setCatalogError] = useState('');
  const [serviceError, setServiceError] = useState('');
  const [workflowError, setWorkflowError] = useState('');
  const [description, setDescription] = useState('');
  const [isHot, setIsHot] = useState(false);
  const [canManage, setCanManage] = useState<boolean>();
  const [visibility, setVisibility] = useState('all');
  const [visibleUsers, setVisibleUsers] = useState<string[]>([]);
  const [visibleGroups, setVisibleGroups] = useState<number[]>([]);
  const [groups, setGroups] = useState<GroupOption[]>([]);
  const [eligibleGroups, setEligibleGroups] = useState<GroupOption[]>([]);
  const [groupWorkflowIds, setGroupWorkflowIds] = useState<number[]>([]);
  const [handlerGroup, setHandlerGroup] = useState<number>();
  const [isEnabled, setIsEnabled] = useState(false);
  const [changing, setChanging] = useState<{ id: number; field: 'hot' | 'enabled' } | null>(null);
  const requiresGroup = workflowId !== undefined && (
    groupWorkflowIds.includes(workflowId) ||
    (workflowId === editingService?.workflow_id && editingService.requires_handler_group)
  );
  const missingGroup = requiresGroup && isEnabled && !eligibleGroups.some(group => group.id === handlerGroup);

  const load = useCallback(async () => {
    const access = await api.portal() as { can_manage?: boolean };
    setCanManage(Boolean(access.can_manage));
    if (!access.can_manage) return;
    const [catalogData, serviceData, workflowData, groupData] = await Promise.all([
      api.listCatalogs() as Promise<{ items?: CatalogItem[] }>,
      api.listServices() as Promise<{ items: ServiceItem[]; eligible_handler_groups: GroupOption[]; requires_handler_group_workflow_ids: number[] }>,
      api.listWorkflows() as Promise<{ items?: WorkflowListItem[] }>,
      api.listWorkflowHandlerGroupOptions(),
    ]);
    setGroups(groupData.items || []);
    setCatalogs(catalogData.items || []);
    setServices(serviceData.items);
    setEligibleGroups(serviceData.eligible_handler_groups);
    setGroupWorkflowIds(serviceData.requires_handler_group_workflow_ids);
    setWorkflows((workflowData.items || []).filter((item) => item.current_version_id));
  }, [api.listCatalogs, api.listServices, api.listWorkflows, api.listWorkflowHandlerGroupOptions, api.portal]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  const startCatalog = (item?: CatalogItem) => {
    setEditingCatalog(item || null);
    setCatalogName(item?.name || '');
    setParentId(item?.parent_id || undefined);
    setCatalogError('');
    setCatalogOpen(true);
  };

  const saveCatalog = async () => {
    if (!catalogName.trim()) {
      setCatalogError(t('itsm.portal.needCatalog'));
      return;
    }
    await api.createCatalog({ id: editingCatalog?.id, name: catalogName.trim(), parent_id: parentId || null });
    setCatalogOpen(false);
    await load();
  };

  const startService = (item?: ServiceItem, enabled = item?.is_enabled ?? true) => {
    setEditingService(item || null);
    setHandlerGroup(eligibleGroups.find(group => group.id === item?.handler_group)?.id);
    setIsEnabled(enabled);
    setServiceName(item?.name || '');
    setServiceCatalogId(item?.catalog_id || catalogId || undefined);
    setWorkflowId(item?.workflow_id);
    setDescription(item?.description || '');
    setIsHot(Boolean(item?.is_hot));
    setVisibility(item?.visibility || "all");
    setVisibleUsers(item?.visible_users || []);
    setVisibleGroups(item?.visible_groups || []);
    setServiceError('');
    setWorkflowError('');
    setServiceOpen(true);
  };

  const saveService = async () => {
    const nextName = serviceName.trim() ? '' : t('itsm.portal.nameRequired');
    const nextWorkflow = workflowId ? '' : t('itsm.portal.workflowRequired');
    setServiceError(nextName);
    setWorkflowError(nextWorkflow);
    if (nextName || nextWorkflow) return;
    if (missingGroup) return;
    await api.createService({
      id: editingService?.id,
      name: serviceName.trim(),
      catalog_id: serviceCatalogId || null,
      workflow_id: workflowId,
      description,
      visibility,
      visible_users: visibleUsers,
      visible_groups: visibleGroups,
      is_hot: isHot,
      is_enabled: isEnabled,
      handler_group: requiresGroup ? handlerGroup ?? null : null,
    });
    setServiceOpen(false);
    message.success(editingService ? t('itsm.portal.saved') : t('itsm.portal.created'));
    await load();
  };

  const toggleFlag = async (item: ServiceItem, field: 'hot' | 'enabled', checked: boolean) => {
    if (field === 'enabled' && checked && item.requires_handler_group) {
      startService(item, true);
      return;
    }
    setChanging({ id: item.id, field });
    try {
      await api.createService(field === 'hot' ? { id: item.id, is_hot: checked } : { id: item.id, is_enabled: checked });
      message.success(t('itsm.portal.updated'));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.common.saveFailed'), message.error);
    } finally {
      setChanging(null);
    }
  };

  const shown = services.filter((item) => {
    if (catalogId && item.catalog_id !== catalogId) {
      return false;
    }
    return !keyword.trim() || item.name.includes(keyword.trim());
  });

  if (canManage === false) return <Alert type="warning" message={t('itsm.portal.noManagePermission')} />;
  if (canManage === undefined) {
    return <div role="status" aria-busy="true" aria-label={t('itsm.portal.servicesLoading')} className="flex h-full min-h-0 gap-4">
      <div aria-hidden="true" className="h-full w-64 shrink-0 rounded-md bg-[var(--color-bg)]" />
      <div aria-hidden="true" className="h-full min-w-0 flex-1 rounded-md bg-[var(--color-bg)] px-4 pt-3">
        <div className="mb-4 ml-auto h-8 w-60 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />
        <div className="h-40 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />
      </div>
    </div>;
  }

  const catalogRow = (selected: boolean) => `group flex min-w-0 cursor-pointer items-center gap-1 rounded-md pr-1 ${selected ? 'bg-[var(--color-primary-bg-active)]' : 'hover:bg-[var(--color-fill-1)]'}`;

  return (
    <div className="flex h-full min-h-0 min-w-0 gap-4">
      <aside className="flex h-full w-64 shrink-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
        <div className="flex h-12 shrink-0 items-center justify-between gap-2">
          <span className="truncate text-sm font-medium text-[var(--color-text-1)]">{t('itsm.portal.catalog')}</span>
          <Tooltip title={t('itsm.portal.newCatalog')}>
            <Button type="text" size="small" aria-label={t('itsm.portal.newCatalog')} icon={<PlusOutlined />} onClick={() => startCatalog()} />
          </Tooltip>
        </div>
        <nav className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-auto pb-3">
          <button
            type="button"
            aria-current={catalogId === null ? 'true' : undefined}
            className={`${catalogRow(catalogId === null)} cursor-pointer px-2 py-2 text-left text-sm ${catalogId === null ? 'font-medium text-[var(--color-primary)]' : 'text-[var(--color-text-1)]'}`}
            onClick={() => setCatalogId(null)}
          >
            <span className="block truncate">{t('itsm.portal.allServices')}</span>
          </button>
          {catalogs.map((item) => {
            const selected = catalogId === item.id;
            return <div key={item.id} className={`${catalogRow(selected)} ${item.parent_id ? 'pl-6' : 'pl-2'}`}>
              <button type="button" aria-current={selected ? 'true' : undefined} className={`min-w-0 flex-1 cursor-pointer truncate py-2 text-left text-sm ${selected ? 'font-medium text-[var(--color-primary)]' : 'text-[var(--color-text-1)]'}`} onClick={() => setCatalogId(item.id)}>
                {item.name}
              </button>
              <span className="flex shrink-0 items-center opacity-0 group-hover:opacity-100 group-focus-within:opacity-100">
                <Tooltip title={t('itsm.common.edit')}>
                  <Button type="text" size="small" aria-label={t('itsm.common.edit')} icon={<EditOutlined />} onClick={() => startCatalog(item)} />
                </Tooltip>
                <Tooltip title={t('itsm.common.delete')}>
                  <span>
                    <Popconfirm title={t('itsm.portal.deleteCatalog')} onConfirm={() => api.deleteCatalog(item.id).then(load).catch((error: unknown) => showItsmError(error, t('itsm.portal.deleteFailed'), message.error))}>
                      <Button type="text" size="small" danger aria-label={t('itsm.common.delete')} icon={<DeleteOutlined />} />
                    </Popconfirm>
                  </span>
                </Tooltip>
              </span>
            </div>;
          })}
        </nav>
      </aside>
      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
          <ItsmListToolbar search={{value:keyword,onChange:setKeyword,placeholder:t('itsm.portal.searchService')}}
            actions={<ItsmCreateButton onClick={() => startService()} />} />
          <CustomTable fill queryKey={`${catalogId}:${keyword}`}
            rowKey="id"
            dataSource={shown}
            locale={{ emptyText: t('itsm.portal.emptyServices') }}
            columns={[
              { title: t('itsm.portal.name'), dataIndex: 'name', key: 'name', render: (value: string, item: ServiceItem) => <ItsmListEntry onClick={() => startService(item)}>{value}</ItsmListEntry> },
              { title: t('itsm.ticket.flow'), dataIndex: 'workflow_name', key: 'workflow_name', width: 180, render: (value: string) => <EllipsisWithTooltip className="w-full truncate" text={value || '--'} /> },
              { title: t('itsm.portal.description'), dataIndex: 'description', key: 'description', render: (value: string) => <EllipsisWithTooltip className="w-full truncate" text={value || '--'} /> },
              {
                title: t('itsm.portal.hot'),
                dataIndex: 'is_hot',
                key: 'is_hot',
                width: 100,
                render: (value: boolean, item: ServiceItem) => (
                  <Switch size="small" className="!min-w-9" checked={value} loading={changing?.id === item.id && changing.field === 'hot'} disabled={changing?.id === item.id} onChange={(checked) => { void toggleFlag(item, 'hot', checked); }} />
                ),
              },
              {
                title: t('itsm.portal.enabled'),
                dataIndex: 'is_enabled',
                key: 'is_enabled',
                width: 88,
                render: (value: boolean, item: ServiceItem) => (
                  <Switch size="small" className="!min-w-9" aria-label={t('itsm.portal.toggleService', undefined, { name: item.name })} checked={value} loading={changing?.id === item.id && changing.field === 'enabled'} disabled={changing?.id === item.id} onChange={checked => { void toggleFlag(item, 'enabled', checked); }} />
                ),
              },
              { fixed: 'right' as const, width: 160,
                title: t('itsm.ticket.action'),
                key: 'actions',
                render: (_value: unknown, item: ServiceItem) => <ItsmRowActions items={[{key: 'action-0', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => startService(item)},
                  {key: 'action-1', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.portal.deleteService'), content: undefined }, onClick: () => { void api.deleteService(item.id).then(load); }}]} />,
              },
            ]}
          />
      </div>
      <ItsmModal formValue={{catalogName,parentId}} title={editingCatalog ? t('itsm.portal.editCatalog') : t('itsm.portal.newCatalog')} open={catalogOpen} onCancel={() => setCatalogOpen(false)} onOk={saveCatalog}>
        <div className="flex flex-col gap-6">
          <FieldRow label={t('itsm.portal.name')} required error={catalogError}>
            <Input status={catalogError ? 'error' : undefined} placeholder={t('itsm.portal.catalogName')} value={catalogName} onChange={(event) => { setCatalogName(event.target.value); setCatalogError(''); }} />
          </FieldRow>
          <FieldRow label={t('itsm.portal.parentCatalog')}>
            <Select
              className="w-full"
              allowClear
              placeholder={t('itsm.portal.parentCatalog')}
              value={parentId}
              options={catalogs.filter((item) => item.id !== editingCatalog?.id).map((item) => ({ value: item.id, label: item.name }))}
              onChange={setParentId}
            />
          </FieldRow>
        </div>
      </ItsmModal>
      <OperateModal formValue={{serviceName,serviceCatalogId,workflowId,description,isHot,isEnabled,handlerGroup,visibility,visibleUsers,visibleGroups}} okButtonProps={{ disabled: missingGroup }} title={editingService ? t('itsm.common.edit') : t('itsm.portal.newService')} open={serviceOpen} onCancel={() => setServiceOpen(false)} onOk={saveService}>
        <div className="flex flex-col gap-6">
          <FieldRow label={t('itsm.portal.name')} required error={serviceError}>
            <Input status={serviceError ? 'error' : undefined} placeholder={t('itsm.portal.serviceName')} value={serviceName} onChange={(event) => { setServiceName(event.target.value); setServiceError(''); }} />
          </FieldRow>
          <FieldRow label={t('itsm.portal.ownerCatalog')}>
            <Select
              className="w-full"
              allowClear
              placeholder={t('itsm.portal.ownerCatalog')}
              value={serviceCatalogId}
              options={catalogs.map((item) => ({ value: item.id, label: item.name }))}
              onChange={setServiceCatalogId}
            />
          </FieldRow>
          <FieldRow label={t('itsm.ticket.flow')} required error={workflowError}>
            <Select
              className="w-full"
              status={workflowError ? 'error' : undefined}
              aria-label={t('itsm.ticket.flow')}
              placeholder={workflows.length ? t('itsm.portal.bindWorkflow') : t('itsm.portal.noWorkflow')}
              value={workflowId}
              options={workflows.map((item) => ({ value: item.id, label: item.name }))}
              onChange={id => { setWorkflowId(id); setHandlerGroup(undefined); setWorkflowError(''); }}
            />
          </FieldRow>
          {requiresGroup && <FieldRow label={t('itsm.portal.handlerGroup')} tip={eligibleGroups.length ? t('itsm.portal.handlerGroupHelp') : undefined}>
            <Select className="w-full" aria-label={t('itsm.portal.handlerGroup')} showSearch allowClear optionFilterProp="label"
              placeholder={t('itsm.portal.selectHandlerGroup')} value={handlerGroup} onChange={setHandlerGroup}
              options={eligibleGroups.map(group => ({ value: group.id, label: group.name }))} />
            {!eligibleGroups.length && <p className="mt-1 text-xs text-[var(--color-text-3)]">{t('itsm.portal.emptyHandlerGroups')}</p>}
          </FieldRow>}
          <FieldRow label={t('itsm.portal.description')} align="start">
            <Input.TextArea rows={3} placeholder={t('itsm.portal.description')} value={description} onChange={(event) => setDescription(event.target.value)} />
          </FieldRow>
          <FieldRow label={t('itsm.portal.visibility')} tip={visibility === 'restricted' ? t('itsm.portal.visibilityHelp') : undefined}>
            <Select className="w-full" aria-label={t('itsm.portal.visibility')} value={visibility} onChange={setVisibility} options={[{ value: 'all', label: t('itsm.portal.allUsers') }, { value: 'restricted', label: t('itsm.portal.selectedUsersGroups') }]} />
          </FieldRow>
          {visibility === 'restricted' && <>
            <FieldRow label={t('itsm.portal.users')}><UserSelector ariaLabel={t('itsm.portal.visibleUsers')} value={visibleUsers} onChange={setVisibleUsers} allowClear /></FieldRow>
            <FieldRow label={t('itsm.portal.userGroups')}><Select className="w-full" aria-label={t('itsm.portal.visibleUserGroups')} mode="multiple" showSearch optionFilterProp="label" value={visibleGroups} onChange={setVisibleGroups} options={groups.map(item => ({ value: item.id, label: item.name }))} /></FieldRow>
          </>}
          <FieldRow label={t('itsm.portal.enabled')}>
            <Switch aria-label={t('itsm.portal.enabled')} checked={isEnabled} onChange={setIsEnabled} />
          </FieldRow>
          <FieldRow label={t('itsm.portal.hot')}>
            <Switch checked={isHot} onChange={setIsHot} />
          </FieldRow>
        </div>
      </OperateModal>
    </div>
  );
}
