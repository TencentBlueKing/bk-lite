'use client';
import { createPagination } from '@/utils/pagination';
import { tableColumn } from '@/components/custom-table/tableColumn';
import './register-asset-pilot';
import React, { useEffect, useState, useRef, useMemo, useCallback } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import {
  Alert,
  Button,
  message,
  Dropdown,
  Space,
  Tooltip,
  Modal,
  Pagination as AntdPagination,
  Checkbox
} from 'antd';
import CatalogScopeSegmented from '@/components/catalog-scope-segmented';
import { StatusToneBadge } from '@/app/monitor/utils/statusTone';
import useApiClient from '@/utils/request';
import { useSearchParams, useRouter, usePathname } from 'next/navigation';
import useMonitorApi from '@/app/monitor/api';
import useIntegrationApi from '@/app/monitor/api/integration';
import useViewApi from '@/app/monitor/api/view';
import { findByMonitorId, sameMonitorId, toMonitorIdString } from '@/app/monitor/utils/monitorIds';
import { buildChainStatusColumns } from '@/app/monitor/(pages)/view/instanceViewColumns';
import ChainTroubleshoot from '@/app/monitor/(pages)/view/chainTroubleshoot';
import OperateDrawer from '@/components/operate-drawer';
import { useMonitorObjectQuery } from '@/app/monitor/hooks/useMonitorObjectQuery';
import { resolveMonitorObjectQueryId } from '@/app/monitor/utils/monitorObjectQuery';
import { comparePackVersions } from '@/app/monitor/utils/collectNeedUpdate';
import assetStyle from './index.module.scss';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  TreeItem,
  ModalRef,
  Organization,
  Pagination,
  TableDataItem,
  ObjectItem
} from '@/app/monitor/types';
import {
  ObjectInstItem,
  TemplateDrawerRef
} from '@/app/monitor/types/integration';
import CustomTable from '@/components/custom-table';
import TimeSelector from '@/components/time-selector';
import { DownOutlined, PlusOutlined } from '@ant-design/icons';
import { useCommon } from '@/app/monitor/context/common';
import { useUserInfoContext } from '@/context/userInfo';
import { useClientData } from '@/context/client';
import { useAssetMenuItems } from '@/app/monitor/hooks/integration/common/assetMenuItems';
import { useModuleLinkApi } from '@/app/module-link/api';
import { canOpenCmdbLink } from '@/app/module-link/monitorCmdb';
import {
  showGroupName,
  getBaseInstanceColumn
} from '@/app/monitor/utils/common';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import TreeSelector from '@/app/monitor/components/treeSelector';
import EditConfig from './updateConfig';
import EditInstance from './editInstance';
import TemplateConfigDrawer from './templateConfigDrawer';
import { canUnbindCollectTemplate } from './templateConfigDrawerLogic';
import { buildMonitorObjectSidebarTree } from '@/app/monitor/utils/monitorObject';
import StandardEmptyState from '@/components/standard-empty-state';
import Permission from '@/components/permission';
import MoreActionsDropdown from '@/components/more-actions-dropdown';
import type { MoreActionsDropdownItem } from '@/components/more-actions-dropdown';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { TableProps, MenuProps } from 'antd';
import type { FilterValue } from 'antd/es/table/interface';
import { cloneDeep } from 'lodash';
import ResizableSidebar from '@/components/resizable-sidebar';
import { resolveEntryDashboardUrl } from '@/app/monitor/dashboards/registry';
import { buildAssetViewUrl } from './viewRoute';
import {
  instanceConfigSearchKeyword,
  sameMonitorInstance
} from './instanceConfigLink';
import { useAssetInstanceDeepLink } from './assetInstanceDeepLink';
import PluginTooltipContent, { PluginTooltipTrigger } from './pluginTooltip';
import { CollectorNodeColumn } from './collectorNodes';
import ReassignCollectorModal from '@/components/reassign-collector-modal';
import { getAssetSearchPlaceholderKey } from '@/app/monitor/utils/assetSearchPlaceholder';
import KeywordSearch from '@/components/keyword-search';

type TableRowSelection<T extends object = object> =
  TableProps<T>['rowSelection'];

const ASSET_IP_FACT = 'asset.ip';
const ASSET_IP_COLUMN_KEY = `summary_fact:${ASSET_IP_FACT}`;
const REDISPATCH_CONFIRM_PAGE_SIZE = 5;

const readAssetIp = (item: TableDataItem) => {
  const facts = item?.summary_facts as Record<string, unknown> | undefined;
  const value = facts?.[ASSET_IP_FACT] ?? item?.ip;
  const text = value == null ? '' : String(value).trim();
  return text;
};

const REDISPATCH_FILTER_FIELDS = [
  'ifdescr_include',
  'iftype_include',
  'ifdescr_exclude',
  'iftype_exclude'
] as const;

type RedispatchFilterMap = Partial<Record<(typeof REDISPATCH_FILTER_FIELDS)[number], string[]>>;

interface RedispatchPreviewConfig {
  config_id?: string;
  config_type?: string;
  hand_edited?: boolean;
  content_changed?: boolean;
  error_type?: string;
  interface_filters?: {
    current?: RedispatchFilterMap;
    next?: RedispatchFilterMap;
    changed?: boolean;
  };
}

interface RedispatchPreviewInstance {
  instance_id?: string;
  plugin_name?: string;
  reason?: string;
  configs?: RedispatchPreviewConfig[];
}

interface RedispatchPreviewResult {
  instances?: RedispatchPreviewInstance[];
}

const formatRedispatchFilters = (
  filters: RedispatchFilterMap | undefined,
  t: (id: string, defaultMessage?: string) => string
) => {
  const lines = REDISPATCH_FILTER_FIELDS.flatMap((field) => {
    const values = filters?.[field] || [];
    if (!values.length) return [];
    return [`${t(`monitor.integrations.filterMutexFields.${field}`)}: ${values.join(', ')}`];
  });
  return lines.length ? lines : [t('monitor.integrations.redispatchCollectConfigFilterAll')];
};

const RedispatchConfirmContent = ({
  rows,
  tip,
  countText,
  preview,
  previewError
}: {
  rows: { id: string; name: string; ip: string }[];
  tip: string;
  countText: string;
  preview?: RedispatchPreviewResult | null;
  previewError?: string;
}) => {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const start = (page - 1) * REDISPATCH_CONFIRM_PAGE_SIZE;
  const pageRows = rows.slice(start, start + REDISPATCH_CONFIRM_PAGE_SIZE);
  const previewByInstance = new Map<string, RedispatchPreviewInstance[]>();
  for (const item of preview?.instances || []) {
    const key = String(item.instance_id || '');
    const current = previewByInstance.get(key) || [];
    current.push(item);
    previewByInstance.set(key, current);
  }
  return (
    <div className="space-y-3">
      <div className="leading-6 text-[var(--color-text-2)]">{tip}</div>
      <div className="text-sm font-medium text-[var(--color-text-1)]">{countText}</div>
      {previewError ? (
        <div className="text-sm text-[var(--color-text-2)]">{previewError}</div>
      ) : null}
      <div className="overflow-hidden rounded border border-[var(--color-border-1)]">
        {pageRows.map((row) => {
          const previewItems = previewByInstance.get(row.id) || [];
          return (
            <div
              key={row.id}
              className="space-y-2 border-b border-[var(--color-border-1)] px-3 py-2 last:border-b-0"
            >
              <div className="flex items-center justify-between gap-3">
                <span className="min-w-0 truncate text-sm text-[var(--color-text-1)]">
                  {row.name}
                </span>
                {row.ip ? (
                  <span className="shrink-0 font-mono text-xs text-[var(--color-text-3)]">
                    {row.ip}
                  </span>
                ) : null}
              </div>
              {previewItems.map((previewItem) => (
                <div key={`${row.id}-${previewItem.plugin_name || 'plugin'}`} className="space-y-1">
                  {previewItem.reason === 'unauthorized' ? (
                    <div className="text-xs text-[var(--color-text-3)]">
                      {t('monitor.integrations.redispatchCollectConfigUnauthorized')}
                    </div>
                  ) : null}
                  {(previewItem.configs || []).map((config) => {
                    const currentFilters = formatRedispatchFilters(config.interface_filters?.current, t);
                    const nextFilters = formatRedispatchFilters(config.interface_filters?.next, t);
                    return (
                      <div key={config.config_id || config.config_type} className="space-y-1 text-xs text-[var(--color-text-2)]">
                        {config.error_type ? (
                          <div>{t('monitor.integrations.redispatchCollectConfigPreviewFailed')}</div>
                        ) : (
                          <>
                            <div>
                              {config.content_changed
                                ? t('monitor.integrations.redispatchCollectConfigContentChanged')
                                : t('monitor.integrations.redispatchCollectConfigContentUnchanged')}
                              {config.hand_edited
                                ? ` · ${t('monitor.integrations.redispatchCollectConfigHandEdited')}`
                                : ''}
                            </div>
                            {config.interface_filters?.changed ? (
                              <>
                                <div>
                                  {t('monitor.integrations.redispatchCollectConfigFilterCurrent')}: {currentFilters.join('；')}
                                </div>
                                <div>
                                  {t('monitor.integrations.redispatchCollectConfigFilterNext')}: {nextFilters.join('；')}
                                </div>
                              </>
                            ) : (
                              <div>
                                {t('monitor.integrations.redispatchCollectConfigFilterKeep')}: {currentFilters.join('；')}
                              </div>
                            )}
                          </>
                        )}
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          );
        })}
      </div>
      {rows.length > REDISPATCH_CONFIRM_PAGE_SIZE ? (
        <div className="flex justify-end">
          <AntdPagination
            size="small"
            current={page}
            pageSize={REDISPATCH_CONFIRM_PAGE_SIZE}
            total={rows.length}
            showSizeChanger={false}
            onChange={setPage}
          />
        </div>
      ) : null}
    </div>
  );
};

const sameStringArray = (left: string[], right: string[]) =>
  left.length === right.length && left.every((item) => right.includes(item));

const normalizeIpList = (values: unknown): string[] => {
  if (!Array.isArray(values)) return [];
  return Array.from(
    new Set(
      values
        .map((item) => String(item ?? '').trim())
        .filter(Boolean)
    )
  );
};

const Asset = () => {
  const { isLoading } = useApiClient();
  const { getMonitorObject } = useMonitorApi();
  const {
    deleteMonitorInstance,
    clearRemovedCollector,
    reassignCollectorNode,
    unbindMonitorPlugin,
    getInstanceListByPrimaryObject,
    previewCollectTemplateConfigs,
    updateCollectTemplateConfigs
  } = useIntegrationApi();
  const { getInstanceQueryParams, getInstanceChainStatus } = useViewApi();
  const { t } = useTranslation();
  const commonContext = useCommon();
  const { convertToLocalizedTime } = useLocalizedTime();
  const searchparams = useSearchParams();
  const deepInstanceId = (searchparams.get('instance_id') || '').trim();
  const deepInstanceName = (searchparams.get('instance_name') || '').trim();
  const deepAction = (searchparams.get('action') || '').trim();
  const router = useRouter();
  const pathname = usePathname();
  const { syncObjectId } = useMonitorObjectQuery();
  const urlObjId = resolveMonitorObjectQueryId({
    searchParams: searchparams,
    fallback: ''
  });
  const authList = useRef(commonContext?.authOrganizations || []);
  const organizationList: Organization[] = authList.current;
  const configRef = useRef<ModalRef>(null);
  const assetAbortControllerRef = useRef<AbortController | null>(null);
  const assetRequestIdRef = useRef<number>(0);
  const instanceRef = useRef<ModalRef>(null);
  const templateDrawerRef = useRef<TemplateDrawerRef>(null);
  const [chainProblem, setChainProblem] = useState(false);
  const [chainTarget, setChainTarget] = useState<{ id: string; name: string } | null>(null);
  const assetMenuItems = useAssetMenuItems();
  const [pagination, setPagination] = useState<Pagination>(createPagination(20));
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const { isSuperUser } = useUserInfoContext();
  const { clientData, loading: clientLoading } = useClientData();
  const { createMonitorCmdbTask } = useModuleLinkApi();
  const [treeLoading, setTreeLoading] = useState<boolean>(false);
  const [treeLoadError, setTreeLoadError] = useState(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [treeData, setTreeData] = useState<TreeItem[]>([]);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [searchText, setSearchText] = useState<string>(() => (
    deepInstanceId ? instanceConfigSearchKeyword(deepInstanceId, deepInstanceName) : ''
  ));
  const [appliedSearch, setAppliedSearch] = useState<string>(() => (
    deepInstanceId ? instanceConfigSearchKeyword(deepInstanceId, deepInstanceName) : ''
  ));
  const appliedSearchRef = useRef(appliedSearch);
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [unassignedCount, setUnassignedCount] = useState<number | undefined>(undefined);
  const [objects, setObjects] = useState<ObjectItem[]>([]);
  const [defaultSelectObj, setDefaultSelectObj] = useState<React.Key>(
    urlObjId ? toMonitorIdString(urlObjId) : ''
  );
  const [objectId, setObjectId] = useState<React.Key>('');
  const [frequence, setFrequence] = useState<number>(0);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [ipFilterOptions, setIpFilterOptions] = useState<string[]>([]);
  // 归属对象（如进程所属主机）的 ID → 名称对照，供「主机名称」列显示名称而非监控 ID。
  const [baseInstanceOptions, setBaseInstanceOptions] = useState<
    TableDataItem[]
  >([]);
  const [selectedAssetIps, setSelectedAssetIps] = useState<string[]>([]);
  const selectedAssetIpsRef = useRef<string[]>([]);
  const [needUpdateOnly, setNeedUpdateOnly] = useState(
    searchparams.get('need_update') === '1'
  );
  const [stalePluginId, setStalePluginId] = useState(
    searchparams.get('monitor_plugin_id') || ''
  );
  const [updatingKeys, setUpdatingKeys] = useState<React.Key[]>([]);
  const [reassignInstanceId, setReassignInstanceId] = useState<string>('');
  const [collectorRefreshKey, setCollectorRefreshKey] = useState(0);
  const [modal, modalContextHolder] = Modal.useModal();

  useEffect(() => {
    selectedAssetIpsRef.current = selectedAssetIps;
  }, [selectedAssetIps]);

  useEffect(() => {
    const nextNeedUpdate = searchparams.get('need_update') === '1';
    const nextPluginId = searchparams.get('monitor_plugin_id') || '';
    setNeedUpdateOnly((prev) => (prev === nextNeedUpdate ? prev : nextNeedUpdate));
    setStalePluginId((prev) => (prev === nextPluginId ? prev : nextPluginId));
  }, [searchparams]);

  const needsAssetIpFilter = useMemo(() => {
    const target = findByMonitorId(objects, objectId);
    return (target?.instance_summary_columns || []).some(
      (column) => column.fact === ASSET_IP_FACT
    );
  }, [objects, objectId]);

  const handleAssetMenuClick: MenuProps['onClick'] = (e) => {
    if (e.key === 'batchDelete') {
      showBatchDeleteConfirm();
      return;
    }
    if (e.key === 'batchUpdateCollectConfig') {
      batchUpdateCollectConfigs();
      return;
    }
    if (e.key === 'batchRedispatchCollectConfig') {
      if (!selectedRowKeys.length) {
        message.warning(t('monitor.integrations.noRedispatchCollectConfig'));
        return;
      }
      confirmRedispatchCollectConfigs(selectedRowKeys);
      return;
    }
    if (e.key === 'batchSyncCmdb') {
      batchSyncCmdbConfirm();
      return;
    }
    openInstanceModal(
      {
        keys: selectedRowKeys
      },
      e.key
    );
  };

  const objectName = findByMonitorId(objects, objectId)?.name || '';
  const showBatchSyncCmdb = canOpenCmdbLink(clientData, clientLoading, objectName);
  const assetMenuWithCmdb = useMemo(() => {
    const items = [...(assetMenuItems || [])];
    if (!showBatchSyncCmdb) return items;
    items.push({
      key: 'batchSyncCmdb',
      label: (
        <Permission className="customMenuItem" requiredPermissions={['Edit']}>
          {t('monitor.integrations.syncToCmdb')}
        </Permission>
      )
    });
    return items;
  }, [assetMenuItems, showBatchSyncCmdb, t]);

  const assetMenuProps = {
    items: assetMenuWithCmdb,
    onClick: handleAssetMenuClick
  };

  const openTemplateDrawer = (
    record: any,
    options?: { selectedConfigId?: string; showTemplateList?: boolean }
  ) => {
    templateDrawerRef.current?.showModal({
      instanceName: record.instance_name,
      instanceId: record.instance_id,
      selectedConfigId: options?.selectedConfigId,
      objName: findByMonitorId(objects, objectId)?.name || '',
      monitorObjId: objectId,
      plugins: record.plugins || [],
      showTemplateList: options?.showTemplateList ?? true,
      allowUnbind: Array.isArray(record.permission)
        ? record.permission.includes('Operate')
        : false
    });
  };

  useAssetInstanceDeepLink({
    instanceId: deepInstanceId,
    instanceName: deepInstanceName,
    action: deepAction,
    objectId: String(objectId || ''),
    objectsReady: objects.length > 0,
    loadRows: async (keyword) => {
      const data = await getInstanceListByPrimaryObject({
        id: String(objectId),
        page: 1,
        page_size: 50,
        name: keyword
      });
      return Array.isArray(data?.results) ? data.results : [];
    },
    openConfig: openTemplateDrawer,
    openReassign: (row) => setReassignInstanceId(String(row.instance_id || deepInstanceId))
  });

  const getPluginLatestVersion = (plugin?: {
    pack_version?: string;
    latest_pack_version?: string;
  }) =>
    String(plugin?.latest_pack_version || plugin?.pack_version || '').trim();

  const getPluginAppliedVersionText = (plugin?: {
    applied_pack_version?: string;
    pack_version?: string;
    latest_pack_version?: string;
    need_update?: boolean;
  }) => {
    const applied = String(plugin?.applied_pack_version || '').trim();
    if (applied) return applied;
    if (plugin?.need_update) {
      return t('monitor.integrations.unknownAppliedPack');
    }
    return (
      getPluginLatestVersion(plugin) || t('monitor.integrations.builtinPack')
    );
  };

  const getNeedUpdateHint = (
    version: string,
    direction: 'upgrade' | 'downgrade' | 'align' = 'upgrade'
  ) => {
    const hintKey =
      direction === 'downgrade'
        ? 'monitor.integrations.needUpdateHintDowngrade'
        : direction === 'align'
          ? 'monitor.integrations.needUpdateHintAlign'
          : 'monitor.integrations.needUpdateHint';
    return t(hintKey, '', { version });
  };

  const getTargetVersionLabel = (direction: 'upgrade' | 'downgrade' | 'align') => {
    if (direction === 'downgrade') {
      return t('monitor.integrations.updateCollectConfigConfirmTargetVersionDowngrade');
    }
    if (direction === 'align') {
      return t('monitor.integrations.updateCollectConfigConfirmTargetVersionAlign');
    }
    return t('monitor.integrations.updateCollectConfigConfirmTargetVersion');
  };

  const openChainDrawer = useCallback((row: TableDataItem) => {
    const code = String(row.blocker?.code || '');
    if (!code || code === 'ok') return;
    setChainTarget({
      id: String(row.instance_id || ''),
      name: String(row.instance_name || row.instance_id || '')
    });
  }, []);

  const columns = useMemo(() => {
    const columnItems: ColumnItem[] = [
      {
        ...tableColumn('plugins', t('monitor.integrations.collectionTemplate')),
        onCell: () => ({
          style: {
            overflow: 'hidden'
          }
        }),
        render: (_, record: any) => {
          const plugins = record.plugins || [];
          const canUnbind =
            Array.isArray(record.permission) &&
            record.permission.includes('Operate');
          if (!plugins.length) return <>--</>;

          return (
            <div className="flex max-w-full flex-wrap items-center gap-1">
              {plugins.map((plugin: any) => {
                const isAuto = plugin.collect_mode === 'auto';
                const statusInfo = {
                  color: ['normal', 'online'].includes(plugin.status)
                    ? 'success'
                    : 'error',
                  text: isAuto
                    ? t('monitor.integrations.automatic')
                    : t('monitor.integrations.manual')
                };

                const statusText =
                  plugin.status === 'normal' || plugin.status === 'online'
                    ? t('monitor.integrations.normal')
                    : t('monitor.integrations.unavailable');
                const timeText = plugin.time
                  ? convertToLocalizedTime(plugin.time)
                  : '--';
                const packVersionText = getPluginAppliedVersionText(plugin);
                const upgradeTargetVersion =
                  getPluginLatestVersion(plugin) ||
                  t('monitor.integrations.builtinPack');
                const updateDirection = comparePackVersions(
                  packVersionText ===
                    t('monitor.integrations.unknownAppliedPack')
                    ? ''
                    : packVersionText,
                  getPluginLatestVersion(plugin)
                );
                const needUpdateHint = getNeedUpdateHint(
                  upgradeTargetVersion,
                  updateDirection
                );
                const tooltipTitle = (
                  <PluginTooltipContent
                    statusText={statusText}
                    lastReportTimeLabel={t(
                      'monitor.integrations.lastReportTime'
                    )}
                    timeText={timeText}
                    collectionNodeLabel={t(
                      'monitor.integrations.collectionNode'
                    )}
                    notAssociatedText={t(
                      'monitor.integrations.notAssociated'
                    )}
                    packVersionLabel={t('monitor.integrations.packVersion')}
                    packVersionText={packVersionText}
                    collectMode={plugin.collect_mode}
                    collectorNodes={plugin.collector_nodes}
                    removedNodeLabel={t('monitor.integrations.collectorNodeRemoved')}
                  />
                );

                return (
                  <React.Fragment key={plugin.name}>
                    <style>{`
                      .asset-tooltip.ant-tooltip {
                        max-width: none;
                      }
                    `}</style>
                    <span className="flex w-full min-w-0 flex-nowrap items-center gap-1">
                      <PluginTooltipTrigger
                        ariaLabel={`${plugin.display_name || '--'}，${statusText}`}
                        color={statusInfo.color}
                        closable={
                          canUnbind &&
                          canUnbindCollectTemplate(plugin, plugins)
                        }
                        onClose={() => confirmUnbindTemplate(record, plugin)}
                        onActivate={() =>
                          openTemplateDrawer(record, {
                            selectedConfigId: isAuto ? plugin.name : undefined,
                            showTemplateList: false
                          })
                        }
                        title={tooltipTitle}
                      >
                        {plugin.display_name || '--'}
                      </PluginTooltipTrigger>
                      {plugin.need_update ? (
                        <Tooltip title={needUpdateHint}>
                          <StatusToneBadge
                            className="m-0 shrink-0 whitespace-nowrap"
                            tone="warning"
                            label={
                              updateDirection === 'upgrade'
                                ? t('monitor.integrations.needUpdate')
                                : t('monitor.integrations.needUpdateAlignShort')
                            }
                          />
                        </Tooltip>
                      ) : null}
                    </span>
                  </React.Fragment>
                );
              })}
            </div>
          );
        }
      },
      {
        ...tableColumn('collector_nodes', t('monitor.integrations.collectionNode')),
        onCell: () => ({
          style: {
            overflow: 'hidden'
          }
        }),
        render: (_, record) => (
          <CollectorNodeColumn
            plugins={record.plugins}
            notAssociatedText={t('monitor.integrations.notAssociated')}
            offlineText={t('monitor.integrations.collectorNodeOffline')}
            removedText={t('monitor.integrations.collectorNodeRemovedShort')}
            removedDetailText={t('monitor.integrations.collectorNodeRemoved')}
            clearRemovedText={t('monitor.integrations.clearCollectorConfigShort')}
            clearRemovedHint={t('monitor.integrations.clearCollectorConfig')}
            reassignText={t('monitor.integrations.reassignCollectorNodeShort')}
            reassignHint={t('monitor.integrations.reassignCollectorNode')}
            onClearRemoved={() => {
              Modal.confirm({
                title: t('monitor.integrations.clearCollectorConfig'),
                content: t('monitor.integrations.clearCollectorConfigConfirm'),
                okText: t('common.confirm'),
                cancelText: t('common.cancel'),
                onOk: async () => {
                  await clearRemovedCollector({
                    instance_id: record.instance_id
                  });
                  message.success(t('common.updateSuccess'));
                  setCollectorRefreshKey((key) => key + 1);
                }
              });
            }}
            onReassign={() => setReassignInstanceId(String(record.instance_id))}
          />
        )
      },
      {
        ...tableColumn('organization', t('monitor.group')),
        onCell: () => ({
          style: {
            minWidth: 120
          }
        }),
        render: (_, { organization }) => (
          <EllipsisWithTooltip
            className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
            text={
              organization?.length
                ? showGroupName(organization, organizationList)
                : t('common.unassigned')
            }
          />
        )
      },
      {
        ...tableColumn('external_id', t('monitor.views.externalId')),
        width: 80,
        ellipsis: true,
        onHeaderCell: () => ({
          style: { width: 80, minWidth: 80, maxWidth: 80 },
        }),
        onCell: () => ({
          style: {
            width: 80,
            minWidth: 80,
            maxWidth: 80,
            overflow: 'hidden',
          },
        }),
        render: (_, record: TableDataItem) => {
          const cmdbId = record.cmdb_id ? String(record.cmdb_id) : '--';
          const nodeId = record.node_id ? String(record.node_id) : '--';
          return (
            <Tooltip
              title={
                <div className="text-xs leading-5">
                  <div>
                    {t('monitor.views.cmdbId')}: {cmdbId}
                  </div>
                  <div>
                    {t('monitor.views.nodeId')}: {nodeId}
                  </div>
                </div>
              }
            >
              <div
                className="block overflow-hidden cursor-default"
                style={{ width: 64, maxWidth: 64 }}
              >
                <div className="overflow-hidden text-ellipsis whitespace-nowrap font-mono text-[12px] leading-[18px]">
                  {cmdbId}
                </div>
                <div className="overflow-hidden text-ellipsis whitespace-nowrap font-mono text-[12px] leading-[18px] text-[var(--color-text-3)]">
                  {nodeId}
                </div>
              </div>
            </Tooltip>
          );
        },
      },
      ...buildChainStatusColumns({
        t,
        problemOnly: chainProblem,
        onOpen: openChainDrawer
      }),
      {
        title: t('common.action'),
        key: 'action',
        dataIndex: 'action',
        width: 280,
        fixed: 'right',
        render: (_, record) => {
          const canOperate = Array.isArray(record.permission)
            ? record.permission.includes('Operate')
            : false;
          const moreItems: MoreActionsDropdownItem[] = [];
          if (canOperate && record.need_update && !record.can_update) {
            moreItems.push({
              key: 'goToEdit',
              label: t('monitor.integrations.goToEditConfig'),
              permission: 'Edit',
              onClick: () => openHandEditedConfig(record)
            });
          }
          if (canOperate) {
            moreItems.push({
              key: 'remove',
              label: t('common.remove'),
              permission: 'Delete',
              danger: true,
              confirm: {
                title: t('common.deleteTitle'),
                content: t('common.deleteContent')
              },
              onClick: () => deleteInstConfirm(record)
            });
            moreItems.push({
              key: 'redispatch',
              label: t('monitor.integrations.redispatchCollectConfig'),
              permission: 'Edit',
              disabled: updatingKeys.includes(record.instance_id),
              onClick: () =>
                confirmRedispatchCollectConfigs([record.instance_id])
            });
          }
          return (
            <>
              <Button
                type="link"
                onClick={() => checkDetail(record as ObjectInstItem)}
              >
                {t('monitor.view')}
              </Button>
              <Permission
                requiredPermissions={['Edit']}
                instPermissions={record.permission}
              >
                <Button
                  type="link"
                  className="ml-[10px]"
                  onClick={() => openInstanceModal(record, 'edit')}
                >
                  {t('common.edit')}
                </Button>
              </Permission>
              <Permission
                requiredPermissions={['Edit']}
                instPermissions={record.permission}
              >
                <Button
                  type="link"
                  className="ml-[10px]"
                  onClick={() =>
                    openTemplateDrawer(record, { showTemplateList: true })
                  }
                >
                  {t('monitor.integrations.configure')}
                </Button>
              </Permission>
              {record.can_update ? (
                <Permission
                  requiredPermissions={['Edit']}
                  instPermissions={record.permission}
                >
                  <Button
                    type="link"
                    className="ml-[10px]"
                    loading={updatingKeys.includes(record.instance_id)}
                    onClick={() =>
                      confirmUpgradeCollectConfigs(
                        [record.instance_id],
                        record
                      )
                    }
                  >
                    {t('monitor.integrations.updateCollectConfig')}
                  </Button>
                </Permission>
              ) : null}
              {record.need_update && !record.can_update ? (
                <Permission
                  requiredPermissions={['Edit']}
                  instPermissions={record.permission}
                >
                  <Button
                    type="link"
                    className="ml-[10px]"
                    loading={updatingKeys.includes(record.instance_id)}
                    onClick={() =>
                      confirmDiscardHandEditedCollectConfigs(record)
                    }
                  >
                    {t('monitor.integrations.discardHandEditedAndUpgrade')}
                  </Button>
                </Permission>
              ) : null}
              {moreItems.length ? (
                <MoreActionsDropdown
                  items={moreItems}
                  buttonType="link"
                  buttonSize="middle"
                  placement="bottomRight"
                />
              ) : null}
            </>
          );
        }
      }
    ];
    const row = findByMonitorId(objects, objectId) || {};
    const mergedIpOptions = Array.from(
      new Set(
        [
          ...ipFilterOptions,
          ...selectedAssetIps,
          ...tableData.flatMap((item) => {
            const facts = item?.summary_facts as
              | Record<string, unknown>
              | undefined;
            const factIp = facts?.[ASSET_IP_FACT];
            const fallbackIp = item?.ip;
            return [factIp, fallbackIp]
              .filter((value) => value != null && value !== '')
              .map((value) => String(value).trim());
          })
        ].filter(Boolean)
      )
    ).sort((left, right) =>
      left.localeCompare(right, undefined, { numeric: true })
    );
    const assetIpFilters = mergedIpOptions.map((ip) => ({
      text: ip,
      value: ip
    }));
    const lockedWidths: Record<string, number> = {
      [ASSET_IP_COLUMN_KEY]: 148,
      plugins: 220,
      collector_nodes: 208,
      chain_blocker: 112,
      organization: 120,
      external_id: 80
    };
    return [
      ...getBaseInstanceColumn({
        objects,
        row: row as ObjectItem,
        t,
        queryData: baseInstanceOptions,
        ipFilterOptions: mergedIpOptions
      }),
      ...columnItems
    ].map((column) => {
      const key = String(column.key);
      let withWidth = column;
      if (lockedWidths[key]) {
        withWidth = { ...column, width: lockedWidths[key], lockWidth: true };
      } else if (!column.width && column.key !== 'action') {
        const width = column.key === 'instance_name' ? 168 : 150;
        withWidth = { ...column, width };
      }
      // 资产页未接归属对象的后端过滤，这里只借对照表显示名称，不展示列头筛选。
      if (withWidth.key === 'base_instance_name') {
        return { ...withWidth, filters: undefined };
      }
      if (String(withWidth.key) !== ASSET_IP_COLUMN_KEY) return withWidth;
      return {
        ...withWidth,
        filterMultiple: true,
        filterSearch: true,
        filterParam: ASSET_IP_FACT,
        filters: assetIpFilters.length ? assetIpFilters : undefined,
        filteredValue: selectedAssetIps.length ? selectedAssetIps : null
      };
    });
  }, [
    objects,
    objectId,
    t,
    convertToLocalizedTime,
    ipFilterOptions,
    baseInstanceOptions,
    selectedAssetIps,
    tableData,
    organizationList,
    updatingKeys,
    openChainDrawer,
    chainProblem
  ]);

  const enableOperateAsset = useMemo(() => {
    if (!selectedRowKeys.length) return true;
    return false;
  }, [selectedRowKeys]);

  useEffect(() => {
    if (!isLoading) {
      getObjects();
    }
  }, [isLoading]);

  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  const fetchUnassignedCount = useCallback(async (currentObjId: React.Key) => {
    if (!isSuperUser || !currentObjId) {
      setUnassignedCount(0);
      return;
    }
    try {
      const data = await getInstanceListByPrimaryObject({
        id: String(currentObjId),
        page: 1,
        page_size: 1,
        unassigned: true,
      });
      setUnassignedCount(data?.count || 0);
    } catch {
      setUnassignedCount(0);
    }
  }, [isSuperUser, getInstanceListByPrimaryObject]);

  useEffect(() => {
    if (objectId) {
      getAssetInsts(objectId);
      void fetchUnassignedCount(objectId);
    } else {
      setUnassignedCount(0);
    }
  }, [objectId, fetchUnassignedCount, isSuperUser]);

  useEffect(() => {
    if (objectId) {
      getAssetInsts(objectId);
    }
  }, [pagination.current, pagination.pageSize, unassignedOnly]);

  useEffect(() => {
    if (objectId) {
      getAssetInsts(objectId);
    }
  }, [needUpdateOnly, stalePluginId, chainProblem]);

  useEffect(() => {
    if (objectId) {
      getAssetInsts(objectId);
    }
  }, [selectedAssetIps]);

  // 与监控视图一致：有 asset.ip 摘要列时拉取去重候选 IP。
  useCurrentEffect(({ guard }) => {
    if (!objectId || !needsAssetIpFilter) {
      setIpFilterOptions([]);
      setBaseInstanceOptions([]);
      return;
    }
    const objName = findByMonitorId(objects, objectId)?.name;
    if (!objName) return;
    getInstanceQueryParams(objName, { monitor_object_id: objectId })
      .then(guard((data) => {
        setIpFilterOptions(
          normalizeIpList(
            Array.isArray(data?.asset_ips) ? data.asset_ips : []
          ).sort((left, right) =>
            left.localeCompare(right, undefined, { numeric: true })
          )
        );
        setBaseInstanceOptions(
          Array.isArray(data?.cluster) ? data.cluster : []
        );
      }))
      .catch(guard(() => {
        setIpFilterOptions([]);
        setBaseInstanceOptions([]);
      }));
  }, [objectId, needsAssetIpFilter, objects, getInstanceQueryParams]);

  useEffect(() => {
    if (!frequence) return;
    const timer = setInterval(() => {
      getObjects('timer');
      getAssetInsts(objectId, 'timer');
    }, frequence);
    return () => clearInterval(timer);
  }, [
    frequence,
    objectId,
    pagination.current,
    pagination.pageSize,
    appliedSearch,
    unassignedOnly,
    needUpdateOnly,
    stalePluginId,
    chainProblem
  ]);

  const onRefresh = () => {
    getObjects();
    getAssetInsts(objectId);
  };

  const onFrequenceChange = (val: number) => {
    setFrequence(val);
  };

  const cancelAllRequests = () => {
    assetAbortControllerRef.current?.abort();
  };

  const handleObjectChange = (id: string) => {
    cancelAllRequests();
    setTableData([]);
    setSelectedRowKeys([]);
    setSelectedAssetIps([]);
    selectedAssetIpsRef.current = [];
    setIpFilterOptions([]);
    setBaseInstanceOptions([]);
    setStalePluginId('');
    setPagination((prev) => ({ ...prev, current: 1 }));
    setObjectId(id);
    syncObjectId(id);
  };

  const openInstanceModal = (row = {}, type: string) => {
    instanceRef.current?.showModal({
      title: t(`common.${type}`),
      type,
      form: row
    });
  };

  const checkDetail = (row: ObjectInstItem) => {
    const monitorItem = objects.find(
      (item: ObjectItem) => sameMonitorId(item.id, objectId)
    );
    const url = buildAssetViewUrl({
      objectId: objectId || '',
      monitorItem,
      row,
      resolveProfessionalDashboardUrl: (objectName, objectDisplayName, queryString) =>
        resolveEntryDashboardUrl({
          monitorObjectName: objectName,
          monitorObjectDisplayName: objectDisplayName,
          instancePlugins: Array.isArray(row.plugins) ? row.plugins : undefined,
          queryString,
        }),
    });
    router.push(url);
  };

  const handleTableChange = (
    paginationConfig: any,
    filters?: Record<string, FilterValue | null>
  ) => {
    if (filters && 'chain_blocker' in filters) {
      const selected = filters.chain_blocker;
      const next =
        Array.isArray(selected) && selected.map(String).includes('problem');
      if (next !== chainProblem) {
        setChainProblem(next);
        setPagination((prev: Pagination) => ({
          ...prev,
          current: 1
        }));
        return;
      }
    }
    if (filters && ASSET_IP_COLUMN_KEY in filters) {
      const next = normalizeIpList(filters[ASSET_IP_COLUMN_KEY]);
      if (!sameStringArray(next, selectedAssetIps)) {
        setSelectedAssetIps(next);
        selectedAssetIpsRef.current = next;
        setTableData([]);
        setPagination((prev: Pagination) => ({
          ...prev,
          current: 1
        }));
        return;
      }
    }
    setPagination(paginationConfig);
  };

  const getAssetInsts = async (objectId: React.Key, type?: string) => {
    assetAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    assetAbortControllerRef.current = abortController;
    const currentRequestId = ++assetRequestIdRef.current;
    try {
      setTableLoading(type !== 'timer');
      if (type !== 'timer') setListLoadError(false);
      const selectedIps = selectedAssetIpsRef.current;
      const params = {
        page: pagination.current,
        page_size: pagination.pageSize,
        name: type === 'clear' ? '' : appliedSearchRef.current,
        id: String(objectId),
        ...(unassignedOnly ? { unassigned: true } : {}),
        ...(selectedIps.length
          ? { vm_params: { [ASSET_IP_FACT]: selectedIps.join(',') } }
          : {}),
        ...(needUpdateOnly
          ? {
            need_update: true,
            ...(stalePluginId
              ? { monitor_plugin_id: stalePluginId }
              : {})
          }
          : {}),
        ...(chainProblem ? { chain_problem: 1 as const } : {})
      };
      const data = await getInstanceListByPrimaryObject(params, {
        signal: abortController.signal
      });
      if (currentRequestId !== assetRequestIdRef.current) return;
      const results: TableDataItem[] = data?.results || [];
      setListLoadError(false);
      setTableData(results);
      const totalCount = data?.count || 0;
      setPagination((prev: Pagination) => ({
        ...prev,
        total: totalCount
      }));
      if (unassignedOnly) {
        setUnassignedCount(totalCount);
      }
      const instanceIds = results
        .map((item) => String(item.instance_id || ''))
        .filter(Boolean);
      if (!instanceIds.length) return;
      // 卡点不挡住列表首屏，列表返回后再补。
      getInstanceChainStatus(
        objectId,
        { instance_ids: instanceIds },
        { signal: abortController.signal }
      )
        .then((payload: { results?: TableDataItem[] }) => {
          if (
            currentRequestId !== assetRequestIdRef.current ||
            abortController.signal.aborted
          ) {
            return;
          }
          const chainRows = payload?.results || [];
          if (!chainRows.length) return;
          const byId = new Map<string, TableDataItem>(
            chainRows.map((item) => [String(item.instance_id || ''), item])
          );
          setTableData((current) =>
            current.map((row) => {
              const extra = byId.get(String(row.instance_id || ''));
              if (!extra) return row;
              return {
                ...row,
                ...extra,
                id: row.id,
                instance_id: row.instance_id
              };
            })
          );
        })
        .catch(() => undefined);
    } catch (error: any) {
      if (currentRequestId !== assetRequestIdRef.current) return;
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      setListLoadError(true);
    } finally {
      if (currentRequestId === assetRequestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!collectorRefreshKey || !objectId) return;
    void getAssetInsts(objectId);
  }, [collectorRefreshKey]);

  const getObjects = async (type?: string) => {
    try {
      setTreeLoading(type !== 'timer');
      if (type !== 'timer') setTreeLoadError(false);
      const params = {
        name: '',
        add_instance_count: true
      };
      const data = await getMonitorObject(params);
      setObjects(data);
      const _treeData = getTreeData(cloneDeep(data));
      setTreeData(_treeData);
      setTreeLoadError(false);
      const defaultKey = resolveMonitorObjectQueryId({
        searchParams: searchparams,
        objects: data,
        fallback: defaultSelectObj || data[0]?.id
      });
      if (defaultKey) {
        setDefaultSelectObj(toMonitorIdString(defaultKey));
      }
    } catch {
      if (type !== 'timer') {
        setTreeLoadError(true);
        setObjects([]);
        setTreeData([]);
      }
    } finally {
      setTreeLoading(false);
    }
  };

  const getTreeData = (data: ObjectItem[]): TreeItem[] => {
    return buildMonitorObjectSidebarTree(
      data,
      (item) => ({
        title: item.display_name || '--',
        label: item.name || '--',
        key: toMonitorIdString(item.id),
        icon: item.icon,
        count: item.instance_count ?? 0,
        children: []
      }),
      { attachCloudDerivatives: false }
    );
  };

  const confirmUnbindTemplate = (row: any, plugin: any) => {
    const templateName = plugin?.display_name || plugin?.name || '--';
    modal.confirm({
      title: t('monitor.integrations.unbindTemplateTitle'),
      content:
        plugin?.collect_type === 'script' || plugin?.template_type === 'script'
          ? t(
            'monitor.integrations.scriptUnbindContent',
            '只移除这份脚本采集，不会删除该实例，也不影响其它采集。'
          )
          : t('monitor.integrations.unbindTemplateContent', '', {
            name: templateName
          }),
      centered: true,
      okText: t('common.delete'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      onOk: async () => {
        await unbindMonitorPlugin({
          instance_id: row.instance_id,
          monitor_plugin_id: plugin.plugin_id
        });
        message.success(t('monitor.integrations.unbindTemplateSuccess'));
        const keyword = instanceConfigSearchKeyword(
          String(row.instance_id || ''),
          String(row.instance_name || '')
        );
        const [refreshed] = await Promise.all([
          getInstanceListByPrimaryObject({
            id: String(objectId),
            page: 1,
            page_size: 50,
            name: keyword
          }),
          getAssetInsts(objectId)
        ]);
        const refreshedRow = (refreshed?.results || []).find(
          (item: { instance_id?: unknown }) =>
            sameMonitorInstance(item.instance_id, row.instance_id)
        );
        const nextPlugins = Array.isArray(refreshedRow?.plugins)
          ? refreshedRow.plugins
          : (row.plugins || []).filter(
            (item: { plugin_id?: unknown }) =>
              String(item.plugin_id) !== String(plugin.plugin_id)
          );
        templateDrawerRef.current?.syncPlugins(row.instance_id, nextPlugins);
      }
    });
  };

  const deleteInstConfirm = async (row: any) => {
    const data = {
      instance_ids: [row.instance_id],
      clean_child_config: true
    };
    await deleteMonitorInstance(data);
    message.success(t('common.successfullyDeleted'));
    setSelectedRowKeys((keys) =>
      keys.filter((key) => key !== row.instance_id)
    );
    await refreshAfterDeletionSafely(1);
  };

  const refreshAfterDeletion = async (deletedCount: number) => {
    const remainingTotal = Math.max(0, pagination.total - deletedCount);
    const lastPage = Math.max(1, Math.ceil(remainingTotal / pagination.pageSize));
    const targetPage = Math.min(pagination.current, lastPage);

    setPagination((prev) => ({
      ...prev,
      current: targetPage,
      total: remainingTotal
    }));

    if (targetPage === pagination.current) {
      await Promise.all([getObjects(), getAssetInsts(objectId)]);
      return;
    }
    await getObjects();
  };

  const refreshAfterDeletionSafely = async (deletedCount: number) => {
    try {
      await refreshAfterDeletion(deletedCount);
    } catch {
      message.warning(
        `${t('common.successfullyDeleted')} ${t('common.fetchFailed')}`
      );
    }
  };

  const batchDeleteInstConfirm = async () => {
    const instanceIds = [...selectedRowKeys];
    const data = {
      instance_ids: instanceIds,
      clean_child_config: true
    };
    await deleteMonitorInstance(data);
    setSelectedRowKeys([]);
    message.success(t('common.successfullyDeleted'));
    await refreshAfterDeletionSafely(instanceIds.length);
  };

  const showBatchDeleteConfirm = () => {
    const selectedCount = selectedRowKeys.length;
    if (!selectedCount) return;

    modal.confirm({
      title: t('common.batchDelete'),
      content: `${t('common.selected')} ${selectedCount} ${t(
        'common.items'
      )} · ${t('common.deleteContent')}`,
      centered: true,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      onOk: batchDeleteInstConfirm
    });
  };

  const reloadFromFirstPage = (type?: string) => {
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    getAssetInsts(objectId, type);
  };

  const submitSearch = (value: string) => {
    setSearchText(value);
    setAppliedSearch(value);
    appliedSearchRef.current = value;
    reloadFromFirstPage(value ? undefined : 'clear');
  };

  const openHandEditedConfig = (record: any) => {
    const plugins = record.plugins || [];
    const target =
      plugins.find((plugin: any) => plugin.need_update && plugin.hand_edited) ||
      plugins.find((plugin: any) => plugin.need_update);
    openTemplateDrawer(record, {
      selectedConfigId: target?.name,
      showTemplateList: !target
    });
  };

  const reportCollectUpdateResult = (
    result: {
      updated?: string[];
      skipped?: Array<{ reason?: string }>;
      failed?: unknown[];
      truncated?: boolean;
      max_instances?: number;
    },
    mode: 'upgrade' | 'redispatch' = 'upgrade'
  ) => {
    const updated = result?.updated?.length || 0;
    const skippedItems = result?.skipped || [];
    const skipped = skippedItems.length;
    const unauthorized = skippedItems.filter(
      (item) => item?.reason === 'unauthorized'
    ).length;
    const handEdited = skippedItems.filter(
      (item) => item?.reason === 'hand_edited'
    ).length;
    const failed = result?.failed?.length || 0;
    const truncatedKey =
      mode === 'redispatch'
        ? 'monitor.integrations.redispatchCollectConfigTruncated'
        : 'monitor.integrations.updateCollectConfigTruncated';
    const partialKey =
      mode === 'redispatch'
        ? 'monitor.integrations.redispatchCollectConfigPartial'
        : 'monitor.integrations.updateCollectConfigPartial';
    const successKey =
      mode === 'redispatch'
        ? 'monitor.integrations.redispatchCollectConfigSuccess'
        : 'monitor.integrations.updateCollectConfigSuccess';
    if (result?.truncated) {
      message.warning(
        t(truncatedKey, '', {
          max: result.max_instances || 200
        })
      );
    }
    if (failed || skipped) {
      message.warning(
        t(partialKey, '', {
          updated,
          skipped: handEdited,
          unauthorized,
          failed
        })
      );
      return;
    }
    message.success(t(successKey));
  };

  const updateCollectConfigs = async (
    instanceIds: React.Key[],
    options?: {
      discardHandEdited?: boolean;
      pluginId?: React.Key;
      forceRedispatch?: boolean;
    }
  ) => {
    const forceRedispatch = Boolean(options?.forceRedispatch);
    // 重新下发重渲该实例全部配置，包括页面上改过的。升级探针才按当前可升级插件过滤。
    const pluginId = forceRedispatch
      ? undefined
      : options?.pluginId || stalePluginId || undefined;
    setUpdatingKeys(instanceIds);
    try {
      const result = await updateCollectTemplateConfigs({
        instance_ids: instanceIds,
        ...(pluginId ? { monitor_plugin_id: pluginId } : {}),
        ...(options?.discardHandEdited ? { discard_hand_edited: true } : {}),
        ...(forceRedispatch ? { force_redispatch: true } : {})
      });
      reportCollectUpdateResult(
        result || {},
        forceRedispatch ? 'redispatch' : 'upgrade'
      );
      // 保持「可升级」过滤，刷新后剩余 stale 仍可见。
      await getAssetInsts(objectId);
    } finally {
      setUpdatingKeys([]);
    }
  };

  const confirmRedispatchCollectConfigs = async (instanceIds: React.Key[]) => {
    const rows = tableData
      .filter((item) => instanceIds.includes(item.instance_id as React.Key))
      .map((item) => ({
        id: String(item.instance_id || ''),
        name: String(item.instance_name || item.instance_id || '--'),
        ip: readAssetIp(item)
      }));
    let preview: RedispatchPreviewResult | null = null;
    let previewError = '';
    setUpdatingKeys(instanceIds);
    try {
      preview = (await previewCollectTemplateConfigs({
        instance_ids: instanceIds
      })) as RedispatchPreviewResult;
    } catch {
      previewError = t('monitor.integrations.redispatchCollectConfigPreviewFailed');
    } finally {
      setUpdatingKeys([]);
    }
    modal.confirm({
      title: t('monitor.integrations.redispatchCollectConfigConfirmTitle'),
      width: 640,
      styles: { body: { maxHeight: 'calc(100vh - 240px)', overflowY: 'auto' } },
      content: (
        <RedispatchConfirmContent
          rows={rows}
          tip={t('monitor.integrations.redispatchCollectConfigConfirmTip')}
          countText={t('monitor.integrations.redispatchCollectConfigCount', '', {
            count: rows.length
          })}
          preview={preview}
          previewError={previewError}
        />
      ),
      centered: true,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: () => updateCollectConfigs(instanceIds, { forceRedispatch: true })
    });
  };

  const confirmUpgradeCollectConfigs = (
    instanceIds: React.Key[],
    record?: any
  ) => {
    const rows = record
      ? [record]
      : tableData.filter((item) =>
        instanceIds.includes(item.instance_id as React.Key)
      );
    const upgradeItems = rows.flatMap((item) =>
      (item.plugins || [])
        .filter((plugin: any) => {
          if (!plugin?.can_update) return false;
          if (stalePluginId) {
            return String(plugin.plugin_id) === String(stalePluginId);
          }
          return true;
        })
        .map((plugin: any) => {
          const currentVersion = getPluginAppliedVersionText(plugin);
          const targetVersion =
            getPluginLatestVersion(plugin) ||
            t('monitor.integrations.builtinPack');
          const direction = comparePackVersions(
            currentVersion === t('monitor.integrations.unknownAppliedPack')
              ? ''
              : currentVersion,
            getPluginLatestVersion(plugin)
          );
          return {
            instanceName: item.instance_name || item.instance_id || '--',
            probeName:
              plugin.display_name ||
              plugin.name ||
              plugin.collector ||
              '--',
            currentVersion,
            targetVersion,
            direction
          };
        })
    );
    if (!upgradeItems.length) {
      message.warning(t('monitor.integrations.noUpdatableCollectConfig'));
      return;
    }
    const hasMixedDirection = upgradeItems.some(
      (item) => item.direction !== upgradeItems[0].direction
    );

    modal.confirm({
      title: t('monitor.integrations.updateCollectConfigConfirmTitle'),
      width: 480,
      content: (
        <div className="max-h-[280px] space-y-3 overflow-y-auto">
          {upgradeItems.map((item, index) => {
            const targetLabel = hasMixedDirection
              ? getTargetVersionLabel(item.direction)
              : getTargetVersionLabel(upgradeItems[0]?.direction || 'upgrade');
            return (
              <div
                key={`${item.instanceName}-${item.probeName}-${index}`}
                className="rounded border border-[var(--color-border-1)] bg-[var(--color-fill-1)] px-3 py-2 text-sm leading-6"
              >
                {upgradeItems.length > 1 ? (
                  <div className="mb-1 text-[var(--color-text-2)]">
                    {item.instanceName}
                    {item.probeName ? ` · ${item.probeName}` : ''}
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[var(--color-text-3)]">
                    {t(
                      'monitor.integrations.updateCollectConfigConfirmCurrentVersion'
                    )}
                  </span>
                  <span className="text-[var(--color-text-1)]">
                    {item.currentVersion}
                  </span>
                  <span className="text-[var(--color-text-3)]">→</span>
                  <span className="text-[var(--color-text-3)]">
                    {targetLabel}
                  </span>
                  <StatusToneBadge className="m-0" tone="warning" label={item.targetVersion} />
                </div>
              </div>
            );
          })}
        </div>
      ),
      centered: true,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: () => updateCollectConfigs(instanceIds)
    });
  };

  const confirmDiscardHandEditedCollectConfigs = (record: any) => {
    const discardPlugins = (record.plugins || []).filter((plugin: any) => {
      if (!plugin?.need_update || plugin?.can_update) return false;
      if (stalePluginId) {
        return String(plugin.plugin_id) === String(stalePluginId);
      }
      return true;
    });
    if (!discardPlugins.length) {
      message.warning(t('monitor.integrations.noUpdatableCollectConfig'));
      return;
    }
    const pluginId =
      discardPlugins.length === 1 ? discardPlugins[0].plugin_id : stalePluginId;
    modal.confirm({
      title: t('monitor.integrations.discardHandEditedConfirmTitle'),
      width: 480,
      content: (
        <div className="space-y-3">
          <div className="text-[var(--color-text-2)] leading-6">
            {t('monitor.integrations.discardHandEditedConfirmTip')}
          </div>
          <div className="max-h-[280px] space-y-3 overflow-y-auto">
            {discardPlugins.map((plugin: any) => (
              <div
                key={plugin.plugin_id || plugin.name}
                className="rounded border border-[var(--color-border-1)] bg-[var(--color-fill-1)] px-3 py-2"
              >
                {[
                  {
                    label: t('monitor.integrations.instanceName'),
                    value: record.instance_name || record.instance_id || '--'
                  },
                  {
                    label: t(
                      'monitor.integrations.updateCollectConfigConfirmProbeName'
                    ),
                    value:
                      plugin.display_name ||
                      plugin.name ||
                      plugin.collector ||
                      '--'
                  },
                  {
                    label: t(
                      'monitor.integrations.updateCollectConfigConfirmCurrentVersion'
                    ),
                    value: getPluginAppliedVersionText(plugin)
                  },
                  {
                    label: t(
                      'monitor.integrations.updateCollectConfigConfirmTargetVersionAlign'
                    ),
                    value:
                      getPluginLatestVersion(plugin) ||
                      t('monitor.integrations.builtinPack')
                  }
                ].map((row) => (
                  <div
                    key={row.label}
                    className="flex gap-3 py-1 text-sm leading-5"
                  >
                    <span className="w-[108px] shrink-0 text-[var(--color-text-3)]">
                      {row.label}
                    </span>
                    <span className="min-w-0 break-all text-[var(--color-text-1)]">
                      {row.value}
                    </span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      ),
      centered: true,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      onOk: () =>
        updateCollectConfigs([record.instance_id], {
          discardHandEdited: true,
          pluginId
        })
    });
  };

  const batchSyncCmdbConfirm = () => {
    const monitorIds = selectedRowKeys.map((key) => String(key));
    if (!monitorIds.length) return;
    const currentObjectName = findByMonitorId(objects, objectId)?.name || '';
    if (!currentObjectName) {
      message.error(t('monitor.integrations.selectMonitorObject'));
      return;
    }
    modal.confirm({
      title: t('monitor.integrations.syncToCmdbConfirm', '', {
        count: monitorIds.length
      }),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      centered: true,
      async onOk() {
        try {
          const task = await createMonitorCmdbTask(monitorIds, currentObjectName);
          const taskId = String(task?.id || '').trim();
          if (!taskId) {
            message.error(t('monitor.integrations.syncToCmdbFailed'));
            return;
          }
          router.push(`/module-link/monitor-cmdb/tasks/${taskId}`);
        } catch {
          message.error(t('monitor.integrations.syncToCmdbFailed'));
        }
      }
    });
  };

  const batchUpdateCollectConfigs = async () => {
    const rows = tableData.filter((item) =>
      selectedRowKeys.includes(item.instance_id as React.Key)
    );
    const updatable = rows.filter((item) => item.can_update);
    if (!updatable.length) {
      message.warning(t('monitor.integrations.noUpdatableCollectConfig'));
      return;
    }
    confirmUpgradeCollectConfigs(
      updatable.map((item) => item.instance_id as React.Key)
    );
  };

  const syncNeedUpdateQuery = (checked: boolean) => {
    const params = new URLSearchParams(searchparams.toString());
    if (checked) {
      params.set('need_update', '1');
    } else {
      params.delete('need_update');
      params.delete('monitor_plugin_id');
      setStalePluginId('');
    }
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  };

  const setNeedUpdateFilter = (checked: boolean) => {
    setNeedUpdateOnly(checked);
    setPagination((prev) => ({ ...prev, current: 1 }));
    syncNeedUpdateQuery(checked);
  };

  // 跳转到集成列表页面进行接入
  const goToIntegration = () => {
    const targetUrl = `/monitor/integration/list?objId=${String(objectId)}`;
    router.push(targetUrl);
  };

  //判断是否禁用按钮
  const onSelectChange = (newSelectedRowKeys: React.Key[]) => {
    setSelectedRowKeys(newSelectedRowKeys);
  };

  const rowSelection: TableRowSelection<TableDataItem> = {
    selectedRowKeys,
    onChange: onSelectChange,
    getCheckboxProps: (record: any) => {
      return {
        disabled: Array.isArray(record.permission)
          ? !record.permission.includes('Operate')
          : false
      };
    }
  };

  const handleCatalogScopeChange = (checked: boolean) => {
    setUnassignedOnly(checked);
    setSelectedRowKeys([]);
    setPagination((prev) => ({ ...prev, current: 1 }));
  };

  return (
    <>
      {modalContextHolder}
      <div className={assetStyle.asset}>
        <ResizableSidebar collapseStorageKey="monitor.integration.asset.sidebarCollapsed">
          <div className={assetStyle.tree}>
            {treeLoadError ? (
              <Alert
                type="error"
                showIcon
                message={t('common.loadFailed')}
                action={(
                  <Button size="small" onClick={() => void getObjects()}>
                    {t('common.retry')}
                  </Button>
                )}
              />
            ) : (
            <TreeSelector
              data={treeData}
              defaultSelectedKey={defaultSelectObj as string}
              onNodeSelect={handleObjectChange}
              loading={treeLoading}
            />
            )}
          </div>
        </ResizableSidebar>
        <div className={assetStyle.table}>
          <div className={assetStyle.search}>
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <KeywordSearch
                allowClear
                placeholder={t(getAssetSearchPlaceholderKey(findByMonitorId(objects, objectId)))}
                aria-label={t(getAssetSearchPlaceholderKey(findByMonitorId(objects, objectId)))}
                className="w-60 max-w-full min-w-0"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                onSearch={submitSearch}
              />
              <Checkbox
                checked={needUpdateOnly}
                onChange={(event) => setNeedUpdateFilter(event.target.checked)}
              >
                {t('monitor.integrations.needUpdateFilter')}
              </Checkbox>
              <CatalogScopeSegmented
                unassignedOnly={unassignedOnly}
                onChange={handleCatalogScopeChange}
                count={unassignedCount}
                resourceName={t('monitor.integrations.monitorInstance', '监控实例')}
              />
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2">
              <div className="flex items-center gap-2">
                <TimeSelector
                  onlyRefresh
                  className="[&>div]:!ml-0"
                  onFrequenceChange={onFrequenceChange}
                  onRefresh={onRefresh}
                />
                <Dropdown
                  overlayClassName="customMenu"
                  menu={assetMenuProps}
                  disabled={enableOperateAsset}
                >
                  <Button>
                    <Space>
                      {t('common.action')}
                      <DownOutlined />
                    </Space>
                  </Button>
                </Dropdown>
              </div>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={goToIntegration}
              >
                {t('monitor.integrations.access')}
              </Button>
            </div>
          </div>
          <div className="min-h-0 min-w-0 flex-1">
            {listLoadError ? (
              <Alert
                className="mb-3"
                type="error"
                showIcon
                message={t('common.loadListFailed')}
                action={(
                  <Button size="small" onClick={() => getAssetInsts(objectId)}>
                    {t('common.retry')}
                  </Button>
                )}
              />
            ) : null}
            {listLoadError && !tableData.length ? null : (
            <CustomTable
              key={String(objectId || 'asset-table')}
              scroll={{ x: 'max-content' }}
              columns={columns}
              dataSource={tableData}
              pagination={pagination}
              loading={tableLoading}
              rowKey="instance_id"
              onChange={handleTableChange}
              rowSelection={rowSelection}
              locale={{
                emptyText: needUpdateOnly ? (
                  <StandardEmptyState
                    description={t('monitor.integrations.needUpdateEmpty')}
                  >
                    <Button
                      type="link"
                      onClick={() => setNeedUpdateFilter(false)}
                    >
                      {t('monitor.integrations.needUpdateEmptyAction')}
                    </Button>
                  </StandardEmptyState>
                ) : undefined
              }}
            />
            )}
          </div>
        </div>
      </div>
      <EditConfig
        ref={configRef}
        onSuccess={() => {
          getAssetInsts(objectId);
          if (objectId) void fetchUnassignedCount(objectId);
        }}
      />
      <EditInstance
        ref={instanceRef}
        organizationList={organizationList}
        onSuccess={() => {
          getAssetInsts(objectId);
          if (objectId) void fetchUnassignedCount(objectId);
        }}
      />
      <ReassignCollectorModal
        open={Boolean(reassignInstanceId)}
        title={t('monitor.integrations.reassignCollectorNode')}
        placeholder={t('monitor.integrations.selectCollectorNode')}
        confirmText={t('common.confirm')}
        cancelText={t('common.cancel')}
        onCancel={() => setReassignInstanceId('')}
        onConfirm={async (nodeId) => {
          await reassignCollectorNode({
            instance_id: reassignInstanceId,
            node_id: nodeId
          });
          message.success(t('common.updateSuccess'));
          setReassignInstanceId('');
          await getAssetInsts(objectId);
        }}
      />
      <OperateDrawer
        width={560}
        title={chainTarget?.name || ''}
        subTitle={t('monitor.views.chainTroubleshoot')}
        visible={Boolean(chainTarget)}
        destroyOnHidden
        classNames={{
          body: 'flex min-h-0 flex-col overflow-hidden'
        }}
        styles={{
          body: { overflow: 'hidden' }
        }}
        onClose={() => setChainTarget(null)}
      >
        {chainTarget ? (
          <ChainTroubleshoot
            monitorObject={objectId}
            instanceId={chainTarget.id}
          />
        ) : null}
      </OperateDrawer>
      <TemplateConfigDrawer
        ref={templateDrawerRef}
        onSuccess={() => getAssetInsts(objectId)}
        onRequestUnbind={({ instanceId, instanceName, plugin, plugins }) =>
          confirmUnbindTemplate(
            {
              instance_id: instanceId,
              instance_name: instanceName,
              plugins
            },
            plugin
          )
        }
      />
    </>
  );
};

export default Asset;
