'use client';
import { createPagination } from '@/utils/pagination';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useEffect, useState, useRef, useMemo } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import {
  Alert,
  Button,
  message,
  Dropdown,
  Popconfirm,
  Space,
  Modal,
  Tag,
  Tooltip
} from 'antd';
import CatalogScopeSegmented from '@/components/catalog-scope-segmented';
import ToolbarSplitShell from '@/components/toolbar-split-shell';
import KeywordSearch from '@/components/keyword-search';
import useApiClient from '@/utils/request';
import useLogApi from '@/app/log/api/integration';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  ModalRef,
  Organization,
  Pagination,
  TableDataItem
} from '@/app/log/types';
import { ObjectItem } from '@/app/log/types/event';
import CustomTable from '@/components/custom-table';
import TimeSelector from '@/components/time-selector';
import { DownOutlined } from '@ant-design/icons';
import { useCommon } from '@/app/log/context/common';
import { useAssetMenuItems } from '@/app/log/hooks/integration/common/other';
import { showGroupName } from '@/app/log/utils/common';
import EditConfig from './updateConfig';
import ReassignCollectorModal from '@/components/reassign-collector-modal';
import EditK8sConfig from './updateK8sConfig';
import EditInstance from './editInstance';
import Permission from '@/components/permission';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { TableProps, MenuProps } from 'antd';
import TreeSelector from '@/app/log/components/tree-selector';
import { useRouter, useSearchParams } from 'next/navigation';
import LogExtractorDrawer from './logExtractorDrawer';
import {
  consumeExtractorCreateHandoff,
  consumeExtractorCreateSample
} from './logExtractorLogic';
import { buildReceiveTree, ReceiveCollectType } from './receiveTree';
import CollectStatusDrawer from './collectStatusDrawer';
import {
  CollectInstanceStatus,
  formatListCollectStatus,
  unavailableListCollectStatus
} from './collectStatusCopy';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
const { confirm } = Modal;

type TableRowSelection<T extends object = object> =
  TableProps<T>['rowSelection'];

const Asset = () => {
  const { isLoading } = useApiClient();
  const {
    getInstanceList,
    deleteLogInstance,
    clearRemovedCollector,
    reassignCollectorNode,
    getCollectTypes,
    getDisplayCategoryEnum,
    getLogExtractors,
    getCollectInstanceStatus,
    getCollectInstanceStatusPage
  } = useLogApi();
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const router = useRouter();
  const searchParams = useSearchParams();
  const commonContext = useCommon();
  const organizationList: Organization[] =
    commonContext?.authOrganizations || [];
  const configRef = useRef<ModalRef>(null);
  const k8sConfigRef = useRef<ModalRef>(null);
  const instanceRef = useRef<ModalRef>(null);
  const instanceAbortControllerRef = useRef<AbortController | null>(null);
  const instanceRequestIdRef = useRef<number>(0);
  const treeAbortControllerRef = useRef<AbortController | null>(null);
  const treeRequestIdRef = useRef<number>(0);
  const assetMenuItems = useAssetMenuItems();
  const [pagination, setPagination] = useState<Pagination>(createPagination(20));
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [statusById, setStatusById] = useState<
    Record<string, CollectInstanceStatus>
  >({});
  const [statusFailed, setStatusFailed] = useState(false);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const appliedSearchRef = useRef(appliedSearch);
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [frequence, setFrequence] = useState<number>(0);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [collectTypes, setCollectTypes] = useState<ReceiveCollectType[]>([]);
  const [categoryEnum, setCategoryEnum] = useState<{ id: string; name: string }[]>([]);
  const [objectId, setObjectId] = useState<React.Key>('');
  const [treeLoading, setTreeLoading] = useState<boolean>(false);
  const [treeLoadError, setTreeLoadError] = useState(false);
  const [collectTypeMap, setCollectTypeMap] = useState<Record<number, string>>(
    {}
  );
  const [extractorInstance, setExtractorInstance] = useState<{
    id: string;
    name: string;
    canOperate: boolean;
  } | null>(null);
  const [extractorAutoCreate, setExtractorAutoCreate] = useState(false);
  const [extractorInitialSample, setExtractorInitialSample] = useState<
    Record<string, unknown> | null
  >(null);
  const [extractorInitialSourceField, setExtractorInitialSourceField] =
    useState<string | null>(null);
  const [reassignInstanceId, setReassignInstanceId] = useState('');
  const [statusInstance, setStatusInstance] = useState<{
    id: string;
    name: string;
  } | null>(null);
  const [collectorRefreshKey, setCollectorRefreshKey] = useState(0);
  const extractorQueryHandled = useRef<string | null>(null);

  const handleAssetMenuClick: MenuProps['onClick'] = (e) => {
    openInstanceModal(
      {
        keys: selectedRowKeys
      },
      e.key
    );
  };

  const assetMenuProps = {
    items: assetMenuItems,
    onClick: handleAssetMenuClick
  };

  const cellsFor = (record: TableDataItem) => {
    if (statusFailed) {
      return unavailableListCollectStatus(t);
    }
    const status = statusById[String(record.id)];
    if (!status) {
      return {
        publishText: '',
        processTag: null,
        processStaleText: null,
        lastLogText: ''
      };
    }
    return formatListCollectStatus(status, t, convertToLocalizedTime);
  };

  const columns: ColumnItem[] = [
    tableColumn('name', t('common.name'), {
      render: (name: string, record: TableDataItem) => (
        <Button
          type="link"
          className="h-auto max-w-full truncate p-0 text-left"
          onClick={(event) => {
            event.stopPropagation();
            setStatusInstance({
              id: String(record.id),
              name: String(name || record.id)
            });
          }}
        >
          {name}
        </Button>
      )
    }),
    tableColumn('node_name', t('log.integration.collectionNode'), {
      render: (_: string, record: TableDataItem) => {
        if (!record.collector_node_removed) {
          return record.node_name || '--';
        }
        const removedName =
          record.removed_collector_node_name || record.node_name || record.removed_collector_node_id;
        return (
          <div className="flex flex-col items-start">
            <span>{`${t('log.integration.collectorNodeRemoved')}：${removedName || '--'}`}</span>
            <span className="inline-flex items-center">
              <Button
                type="link"
                size="small"
                className="px-0"
                onClick={() => {
                  confirm({
                    title: t('log.integration.clearCollectorConfig'),
                    content: t('log.integration.clearCollectorConfigConfirm'),
                    okText: t('common.confirm'),
                    cancelText: t('common.cancel'),
                    onOk: async () => {
                      await clearRemovedCollector({ instance_id: record.id });
                      message.success(t('common.updateSuccess'));
                      setCollectorRefreshKey((key) => key + 1);
                    }
                  });
                }}
              >
                {t('log.integration.clearCollectorConfig')}
              </Button>
              <Button
                type="link"
                size="small"
                onClick={() => setReassignInstanceId(String(record.id))}
              >
                {t('log.integration.reassignCollectorNode')}
              </Button>
            </span>
          </div>
        );
      }
    }),
    tableColumn('collect_type__name', t('log.integration.collectionMethod'), {
      render: (_: string, record: TableDataItem) => {
        return (
          collectTypeMap[record.collect_type_id] ||
          record.collect_type__name ||
          '--'
        );
      }
    }),
    tableColumn('collect_type__collector', t('log.integration.collector'), {
      render: (collector: string, record: TableDataItem) => {
        const name = collector || '--';
        const cells = cellsFor(record);
        if (!cells.processTag) {
          return name;
        }
        const detail = cells.processStaleText
          ? t('log.integration.collectStatus.reportedWithStale', undefined, {
            status: cells.processTag.text,
            stale: cells.processStaleText
          })
          : cells.processTag.text;
        return (
          <div className="flex flex-nowrap gap-1">
            <Tooltip title={detail}>
              <Tag
                aria-label={detail}
                color={cells.processTag.color}
                className="py-1 px-2"
              >
                {name}
              </Tag>
            </Tooltip>
          </div>
        );
      }
    }),
    tableColumn('config_publish', t('log.integration.collectStatus.configPublishTime'), {
      render: (_: unknown, record: TableDataItem) => cellsFor(record).publishText
    }),
    tableColumn('last_log', t('log.integration.collectStatus.lastIngestedColumn'), {
      render: (_: unknown, record: TableDataItem) => cellsFor(record).lastLogText
    }),
    {
      ...tableColumn('organization', t('common.belongingGroup')),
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
      title: t('common.action'),
      key: 'action',
      dataIndex: 'action',
      width: 340,
      fixed: 'right',
      render: (_, record) => (
        <>
          <Permission requiredPermissions={['Edit']}>
            <Button
              type="link"
              onClick={() => openInstanceModal(record, 'edit')}
            >
              {t('common.edit')}
            </Button>
          </Permission>
          <Permission requiredPermissions={['Edit']}>
            <Button
              className="ml-[10px]"
              type="link"
              onClick={() => openConfigModal(record)}
            >
              {t('log.integration.updateConfigration')}
            </Button>
          </Permission>
          <Button
            className="ml-[10px]"
            type="link"
            onClick={() => viewLog(record)}
          >
            {t('log.integration.viewLogs')}
          </Button>
          <Button
            className="ml-[10px]"
            type="link"
            onClick={() =>
              setExtractorInstance({
                id: String(record.id),
                name: String(record.name || record.id),
                canOperate:
                  Array.isArray(record.permission) &&
                  record.permission.includes('Operate')
              })
            }
          >
            {t('log.extractor.title')}
          </Button>
          <Permission requiredPermissions={['Delete']}>
            <Popconfirm
              title={t('common.deleteTitle')}
              description={t('common.deleteContent')}
              okText={t('common.confirm')}
              cancelText={t('common.cancel')}
              okButtonProps={{ loading: confirmLoading }}
              onConfirm={() => deleteInstConfirm(record)}
            >
              <Button type="link" className="ml-[10px]">
                {t('common.remove')}
              </Button>
            </Popconfirm>
          </Permission>
        </>
      )
    }
  ];

  const enableOperateAsset = useMemo(() => {
    if (!selectedRowKeys.length) return true;
    return false;
  }, [selectedRowKeys]);

  const treeData = useMemo(
    () => buildReceiveTree(collectTypes, categoryEnum, t('common.all')),
    [collectTypes, categoryEnum, t]
  );

  useEffect(() => {
    if (!isLoading) {
      getAssetInsts();
    }
  }, [pagination.current, pagination.pageSize, objectId, unassignedOnly]);

  useEffect(() => {
    if (!isLoading) {
      getObjects();
    }
  }, [isLoading]);

  // 组件卸载时取消所有请求
  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  useEffect(() => {
    if (!frequence) return;
    const timer = setInterval(() => {
      getAssetInsts('timer');
    }, frequence);
    return () => clearInterval(timer);
  }, [
    frequence,
    pagination.current,
    pagination.pageSize,
    appliedSearch,
    objectId,
    unassignedOnly
  ]);

  useCurrentEffect(({ isCurrent }) => {
    const extractorId = searchParams.get('extractor');
    if (!extractorId || isLoading) return;
    const matched = tableData.find((row) => String(row.id) === extractorId);
    if (extractorQueryHandled.current === extractorId) {
      if (!matched) return;
      setExtractorInstance((current) => {
        if (!current || current.id !== extractorId) return current;
        return {
          ...current,
          name: String(matched.name || extractorId)
        };
      });
      return;
    }
    extractorQueryHandled.current = extractorId;
    (async () => {
      try {
        const list = await getLogExtractors({ collect_instance: extractorId });
        if (!isCurrent()) return;
        const canOperate = list.can_operate === true;
        const shouldCreate = searchParams.get('create') === '1';
        if (shouldCreate && !canOperate) {
          message.error(t('log.extractor.instanceUnavailable'));
        }
        setExtractorInstance({
          id: extractorId,
          name: String(matched?.name || extractorId),
          canOperate
        });
        setExtractorAutoCreate(shouldCreate && canOperate);
        const handoff = shouldCreate
          ? consumeExtractorCreateHandoff(searchParams.get('handoff'))
          : null;
        setExtractorInitialSample(
          handoff?.event ||
            (shouldCreate
              ? consumeExtractorCreateSample({
                kind: 'instance',
                id: extractorId
              })
              : null)
        );
        setExtractorInitialSourceField(
          handoff?.source_field ||
            (shouldCreate ? searchParams.get('source_field') : null)
        );
      } catch {
        if (isCurrent()) {
          message.error(t('log.extractor.instanceUnavailable'));
        }
      }
    })();
  }, [isLoading, searchParams, tableData]);

  const viewLog = (row: TableDataItem) => {
    const queryString = new URLSearchParams([
      ['query', `instance_id:"${row.id}"`],
      ['log_groups', 'default']
    ]).toString();
    const url = `/log/search?${queryString}`;
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const getObjects = async () => {
    // 取消上一次请求
    treeAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    treeAbortControllerRef.current = abortController;
    const currentRequestId = ++treeRequestIdRef.current;
    try {
      setTreeLoading(true);
      setTreeLoadError(false);
      const [data, categoryEnum] = await Promise.all([
        getCollectTypes(
          { add_instance_count: true },
          { signal: abortController.signal }
        ),
        getDisplayCategoryEnum()
      ]);
      // 只有最新请求才处理数据
      if (currentRequestId !== treeRequestIdRef.current) return;
      const types = (data || []) as ObjectItem[];
      const typeMap = types.reduce(
        (acc: Record<number, string>, item: ObjectItem) => {
          acc[item.id] = item.display_name || item.name;
          return acc;
        },
        {}
      );
      setCollectTypeMap(typeMap);
      setCollectTypes(
        types.map((item) => ({
          id: item.id,
          name: item.name,
          display_name: item.display_name,
          display_category: item.display_category,
          instance_count: typeof item.instance_count === 'number' ? item.instance_count : 0
        }))
      );
      setCategoryEnum(categoryEnum || []);
      setTreeLoadError(false);
    } catch (error: any) {
      if (currentRequestId !== treeRequestIdRef.current) return;
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      setTreeLoadError(true);
      setCollectTypes([]);
    } finally {
      // 只有最新请求才控制 loading
      if (currentRequestId === treeRequestIdRef.current) {
        setTreeLoading(false);
      }
    }
  };

  const onRefresh = () => {
    getObjects();
    getAssetInsts();
  };

  const showDeleteConfirm = () => {
    confirm({
      title: t('common.delConfirm'),
      content: t('common.delConfirmCxt'),
      centered: true,
      onOk() {
        return new Promise(async (resolve) => {
          try {
            await deleteLogInstance({
              clean_child_config: true,
              instance_ids: selectedRowKeys
            });
            message.success(t('common.successfullyDeleted'));
            if (pagination?.current) {
              pagination.current > 1 &&
                tableData.length === 1 &&
                pagination.current--;
            }
            setSelectedRowKeys([]);
            getObjects();
            getAssetInsts();
          } finally {
            resolve(true);
          }
        });
      }
    });
  };

  const onFrequenceChange = (val: number) => {
    setFrequence(val);
  };

  const openConfigModal = (row: TableDataItem = {}) => {
    const targetRef =
      row.collect_type__name === 'kubernetes' ? k8sConfigRef : configRef;
    targetRef.current?.showModal({
      title: t('log.integration.updateConfigration'),
      type: 'edit',
      form: {
        ...row,
        objName: ''
      }
    });
  };

  const openInstanceModal = (row = {}, type: string) => {
    if (type === 'batchDelete') {
      showDeleteConfirm();
      return;
    }
    instanceRef.current?.showModal({
      title: t(`common.${type}`),
      type,
      form: row
    });
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getAssetInsts = async (type?: string) => {
    // 取消上一次请求
    instanceAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    instanceAbortControllerRef.current = abortController;
    const currentRequestId = ++instanceRequestIdRef.current;
    try {
      setTableLoading(type !== 'timer');
      if (type !== 'timer') setListLoadError(false);
      setStatusById({});
      setStatusFailed(false);
      const params = {
        page: pagination.current,
        page_size: pagination.pageSize,
        collect_type_id: objectId === 'all' ? '' : String(objectId),
        name: type === 'clear' ? '' : appliedSearchRef.current,
        ...(unassignedOnly ? { unassigned: true } : {})
      };
      const data = await getInstanceList(params, {
        signal: abortController.signal
      });
      // 只有最新请求才处理数据
      if (currentRequestId !== instanceRequestIdRef.current) return;
      const items = data?.items || [];
      setListLoadError(false);
      setTableData(items);
      setPagination((prev: Pagination) => ({
        ...prev,
        total: data?.count || 0
      }));
      setTableLoading(false);
      const instanceIds = items
        .map((item: TableDataItem) => String(item.id || ''))
        .filter(Boolean);
      if (!instanceIds.length) {
        setStatusById({});
        setStatusFailed(false);
        return;
      }
      try {
        const statusPage = await getCollectInstanceStatusPage(
          { instance_ids: instanceIds },
          { signal: abortController.signal }
        );
        if (currentRequestId !== instanceRequestIdRef.current) return;
        const nextStatus: Record<string, CollectInstanceStatus> = {};
        for (const item of statusPage?.items || []) {
          if (item?.instance_id) {
            nextStatus[String(item.instance_id)] = item;
          }
        }
        setStatusById(nextStatus);
        setStatusFailed(false);
      } catch {
        if (
          abortController.signal.aborted ||
          currentRequestId !== instanceRequestIdRef.current
        ) {
          return;
        }
        setStatusById({});
        setStatusFailed(true);
      }
    } catch (error: any) {
      if (currentRequestId !== instanceRequestIdRef.current) return;
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      setListLoadError(true);
    } finally {
      // 只有最新请求才控制 loading
      if (currentRequestId === instanceRequestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!collectorRefreshKey) return;
    void getAssetInsts();
  }, [collectorRefreshKey]);

  const deleteInstConfirm = async (row: any) => {
    setConfirmLoading(true);
    try {
      const data = {
        instance_ids: [row.id],
        clean_child_config: true
      };
      await deleteLogInstance(data);
      message.success(t('common.successfullyDeleted'));
      getAssetInsts();
      getObjects();
    } finally {
      setConfirmLoading(false);
    }
  };

  const submitSearch = (value: string) => {
    setSearchText(value);
    setAppliedSearch(value);
    appliedSearchRef.current = value;
    if (pagination.current !== 1) {
      setPagination((prev) => ({
        ...prev,
        current: 1
      }));
      return;
    }
    getAssetInsts(value ? undefined : 'clear');
  };

  //判断是否禁用按钮
  const onSelectChange = (newSelectedRowKeys: React.Key[]) => {
    setSelectedRowKeys(newSelectedRowKeys);
  };

  const rowSelection: TableRowSelection<TableDataItem> = {
    selectedRowKeys,
    onChange: onSelectChange
  };

  // 取消所有请求
  const cancelAllRequests = () => {
    instanceAbortControllerRef.current?.abort();
    treeAbortControllerRef.current?.abort();
  };

  const handleObjectChange = async (id: string) => {
    cancelAllRequests();
    setTableData([]);
    setObjectId(id);
  };

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 overflow-hidden">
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
        loading={treeLoading}
        showAllMenu
        defaultSelectedKey="all"
        onNodeSelect={handleObjectChange}
        style={{ width: 236, height: 'calc(100vh - 146px)' }}
      />
      )}
      <div className="min-w-0 flex-1 bg-[var(--color-bg-1)] p-[20px]">
        <ToolbarSplitShell
          leading={(
            <>
              <KeywordSearch
                allowClear
                className="w-60"
                placeholder={t('common.search')}
                value={searchText}
                onChange={(event) => setSearchText(event.target.value)}
                onSearch={submitSearch}
              />
              <CatalogScopeSegmented
                unassignedOnly={unassignedOnly}
                onChange={(checked) => {
                  setUnassignedOnly(checked);
                  setSelectedRowKeys([]);
                  setPagination((prev) => ({ ...prev, current: 1 }));
                }}
              />
            </>
          )}
          trailing={(
            <>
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
              <TimeSelector
                onlyRefresh
                onFrequenceChange={onFrequenceChange}
                onRefresh={onRefresh}
              />
            </>
          )}
        />
        {listLoadError ? (
          <Alert
            className="mb-3"
            type="error"
            showIcon
            message={t('common.loadListFailed')}
            action={(
              <Button size="small" onClick={() => getAssetInsts()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {listLoadError && !tableData.length ? null : (
        <CustomTable
          className="w-full"
          scroll={{ y: 'calc(100vh - 321px)', x: 'max-content' }}
          columns={columns}
          dataSource={tableData}
          pagination={pagination}
          loading={tableLoading}
          rowKey="id"
          onChange={handleTableChange}
          rowSelection={rowSelection}
        ></CustomTable>
        )}
        <ReassignCollectorModal
          open={Boolean(reassignInstanceId)}
          title={t('log.integration.reassignCollectorNode')}
          placeholder={t('log.integration.selectCollectorNode')}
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
            await getAssetInsts();
          }}
        />
        <EditConfig ref={configRef} onSuccess={() => getAssetInsts()} />
        <EditK8sConfig ref={k8sConfigRef} onSuccess={() => getAssetInsts()} />
        <EditInstance
          ref={instanceRef}
          organizationList={organizationList}
          onSuccess={() => getAssetInsts()}
        />
        <CollectStatusDrawer
          open={Boolean(statusInstance)}
          instanceId={statusInstance?.id}
          instanceName={statusInstance?.name}
          onClose={() => setStatusInstance(null)}
          loadStatus={(instanceId) => getCollectInstanceStatus({ instance_id: instanceId })}
        />
        <LogExtractorDrawer
          instance={extractorInstance}
          open={Boolean(extractorInstance)}
          autoCreate={extractorAutoCreate}
          initialSample={extractorInitialSample}
          initialSourceField={extractorInitialSourceField}
          onClose={() => {
            setExtractorInstance(null);
            setExtractorAutoCreate(false);
            setExtractorInitialSample(null);
            setExtractorInitialSourceField(null);
            extractorQueryHandled.current = null;
            if (searchParams.get('extractor')) {
              router.replace('/log/integration/receive');
            }
          }}
        />
      </div>
    </div>
  );
};

export default Asset;
