'use client';
import './register-strategy-pilot';
import React, { useEffect, useState, useRef } from 'react';
import { Alert, Button, Checkbox, message, Switch, Popconfirm } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import SearchActionBar from '@/components/search-action-bar';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import useEventApi from '@/app/monitor/api/event';
import assetStyle from './index.module.scss';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  TreeItem,
  Pagination,
  ObjectItem,
  ModalRef,
  TableDataItem,
  UserItem
} from '@/app/monitor/types';
import { SourceFeild } from '@/app/monitor/types/event';
import CustomTable from '@/components/custom-table';
import SelectAssets from './selectAssets';
import UserAvatar from '@/components/user-avatar';
import { findLabelById } from '@/app/monitor/utils/common';
import { buildMonitorStrategyDetailUrl } from '@/app/monitor/utils/policyRouteUtils';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useSearchParams } from 'next/navigation';
import { useScreenAwareRouter } from '@/console-layout';
import TreeSelector from '@/app/monitor/components/treeSelector';
import ResizableSidebar from '@/components/resizable-sidebar';
import Permission from '@/components/permission';
import { cloneDeep } from 'lodash';
import { useCommon } from '@/app/monitor/context/common';
import usePermissions from '@/hooks/usePermissions';
import { userAvatarIdentity } from '@/utils/userDisplay';
import {
  getPolicyNameDisambiguation
} from '@/app/monitor/utils/policyDisplayName';
import { useMonitorObjectQuery } from '@/app/monitor/hooks/useMonitorObjectQuery';
import {
  resolveMonitorObjectQueryId,
  resolveMonitorObjectTreeKey
} from '@/app/monitor/utils/monitorObjectQuery';
import { buildMonitorObjectSidebarTree } from '@/app/monitor/utils/monitorObject';
import ScanResultDrawer from '@/app/monitor/components/scanResultDrawer';
import { ScanResultBadge } from '@/app/monitor/utils/scanResult';

const canSelectPolicyForDelete = (record: TableDataItem, canDeletePolicies: boolean) => {
  if (!canDeletePolicies) return false;
  const permissions = Array.isArray(record.permission) ? record.permission : ['Operate'];
  return permissions.includes('Operate');
};

const Strategy: React.FC = () => {
  const { t } = useTranslation();
  const { isLoading } = useApiClient();
  const { getMonitorObject } = useMonitorApi();
  const { getMonitorPolicy, patchMonitorPolicy, deleteMonitorPolicy, batchDeleteMonitorPolicy } =
    useEventApi();
  const { hasPermission } = usePermissions();
  const canDeletePolicies = hasPermission(['Delete']);
  const searchParams = useSearchParams();
  const { convertToLocalizedTime } = useLocalizedTime();
  const commonContext = useCommon();
  const userList: UserItem[] = commonContext?.userList || [];
  const router = useScreenAwareRouter();
  const { syncObjectId } = useMonitorObjectQuery();
  const instRef = useRef<ModalRef>(null);
  const policyAbortControllerRef = useRef<AbortController | null>(null);
  const policyRequestIdRef = useRef<number>(0);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [treeLoading, setTreeLoading] = useState<boolean>(false);
  const [treeLoadError, setTreeLoadError] = useState(false);
  const [treeData, setTreeData] = useState<TreeItem[]>([]);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const appliedSearchRef = useRef(appliedSearch);
  const [enableLoading, setEnableLoading] = useState<boolean>(false);
  const [defaultSelectObj, setDefaultSelectObj] = useState<React.Key>('');
  const [objectId, setObjectId] = useState<React.Key>('');
  const [objects, setObjects] = useState<ObjectItem[]>([]);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [problemOnly, setProblemOnly] = useState(false);
  const [scanPolicy, setScanPolicy] = useState<TableDataItem | null>(null);
  const columns: ColumnItem[] = [
    {
      title: t('common.name'),
      dataIndex: 'name',
      key: 'name',
      render: (_, record) => {
        const monitorObj = objects.find((item) => item.id === record.monitor_object);
        const enriched = {
          ...record,
          monitor_object_display_name: monitorObj?.display_name || monitorObj?.name
        };
        const secondary = getPolicyNameDisambiguation(enriched, tableData);
        return (
          <div>
            <div title={String(record.name || '--')}>{record.name || '--'}</div>
            {secondary ? (
              <div
                className="mt-0.5 text-[12px] leading-4 text-[var(--color-text-3)]"
                title={secondary}
              >
                {secondary}
              </div>
            ) : null}
          </div>
        );
      }
    },
    {
      title: t('monitor.events.monitoringTarget'),
      dataIndex: 'source',
      key: 'source',
      render: (_, record) => (
        <Permission
          requiredPermissions={['Edit']}
          instPermissions={record.permission}
        >
          <Button
            type="link"
            onClick={() => {
              openInstModal(record);
            }}
          >
            {record.source.values?.length || 0}
          </Button>
        </Permission>
      )
    },
    {
      title: t('common.creator'),
      dataIndex: 'created_by',
      key: 'created_by',
      render: (_, { created_by }) =>
        created_by ? (
          <UserAvatar {...userAvatarIdentity(created_by, userList)} />
        ) : (
          <>--</>
        )
    },
    {
      title: t('common.createTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      render: (_, { created_at }) => (
        <>{created_at ? convertToLocalizedTime(created_at) : '--'}</>
      )
    },
    {
      title: t('monitor.events.executionTime'),
      dataIndex: 'last_run_time',
      key: 'last_run_time',
      render: (_, { last_run_time }) => (
        <>{last_run_time ? convertToLocalizedTime(last_run_time) : '--'}</>
      )
    },
    {
      title: t('monitor.events.lastScan'),
      dataIndex: 'last_scan_result',
      key: 'last_scan_result',
      width: 220,
      onCell: () => ({
        style: { maxWidth: 220, overflow: 'hidden', whiteSpace: 'normal' }
      }),
      render: (_, record) => {
        const detail = record.last_scan_detail;
        const hasCounts = Boolean(
          detail &&
            (detail.covered != null || detail.hit != null || detail.new_alerts != null)
        );
        return (
          <Button
            type="link"
            className="!h-auto !w-full !max-w-full !justify-start !whitespace-normal !px-0 text-left"
            onClick={() => setScanPolicy(record)}
          >
            <span className="block max-w-full whitespace-normal text-left leading-5">
              <ScanResultBadge result={record.last_scan_result} t={t} />
              {record.last_scan_result === 'locked' && detail?.locked_rounds ? (
                <span className="block text-[12px] text-[var(--color-text-3)]">
                  {t('monitor.events.lockedRounds', undefined, {
                    rounds: Number(detail.locked_rounds)
                  })}
                </span>
              ) : null}
              {record.last_scan_at || hasCounts ? (
                <span className="mt-0.5 block whitespace-normal text-[12px] text-[var(--color-text-3)]">
                  {record.last_scan_at ? convertToLocalizedTime(record.last_scan_at) : '--'}
                  {hasCounts ? (
                    <span className="block">
                      {t('monitor.events.scanCounts', undefined, {
                        covered: String(detail?.covered ?? '--'),
                        hit: String(detail?.hit ?? '--'),
                        alerts: String(detail?.new_alerts ?? '--')
                      })}
                    </span>
                  ) : null}
                </span>
              ) : null}
            </span>
          </Button>
        );
      }
    },
    {
      title: t('monitor.events.effective'),
      dataIndex: 'effective',
      key: 'effective',
      render: (_, record) => (
        <Permission
          requiredPermissions={['Edit']}
          instPermissions={record.permission}
        >
          <Switch
            size="small"
            loading={enableLoading}
            onChange={(val) => handleEffectiveChange(val, record.id as number)}
            checked={record.enable}
          />
        </Permission>
      )
    },
    {
      title: t('common.action'),
      key: 'action',
      dataIndex: 'action',
      width: 120,
      fixed: 'right',
      render: (_, record) => (
        <>
          <Permission
            className="mr-[10px]"
            requiredPermissions={['Edit']}
            instPermissions={record.permission}
          >
            <Button
              type="link"
              onClick={() => linkToStrategyDetail('edit', record as any)}
            >
              {t('common.edit')}
            </Button>
          </Permission>
          <Permission
            requiredPermissions={['Delete']}
            instPermissions={record.permission}
          >
            <Popconfirm
              title={t('common.deleteTitle')}
              description={t('common.deleteContent')}
              okText={t('common.confirm')}
              cancelText={t('common.cancel')}
              okButtonProps={{ loading: confirmLoading }}
              onConfirm={() => deleteConfirm(record.id as React.Key)}
            >
              <Button type="link" danger>{t('common.delete')}</Button>
            </Popconfirm>
          </Permission>
        </>
      )
    }
  ];

  useEffect(() => {
    if (isLoading) return;
    getObjects();
  }, [isLoading]);

  useEffect(() => {
    if (objectId) {
      getAssetInsts(objectId);
    }
  }, [pagination.current, pagination.pageSize, objectId]);

  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  const cancelAllRequests = () => {
    policyAbortControllerRef.current?.abort();
  };

  const handleObjectChange = async (id: string) => {
    cancelAllRequests();
    setSelectedRowKeys([]);
    setObjectId(id);
    syncObjectId(id);
  };

  const openInstModal = (row: TableDataItem) => {
    const title = t('monitor.events.monitoringTarget');
    instRef.current?.showModal({
      title,
      type: 'add',
      form: {
        ...row.source,
        id: row.id
      }
    });
  };

  const onChooseAssets = async (assets: SourceFeild, id: number) => {
    setTableLoading(true);
    patchMonitorPolicy(id, {
      source: assets
    })
      .then(() => {
        message.success(t('common.successfullyModified'));
        getAssetInsts(objectId);
      })
      .catch(() => {
        setTableLoading(false);
      });
  };

  const getParams = (text?: string, problems = problemOnly) => {
    return {
      name: text ? '' : appliedSearchRef.current,
      page: pagination.current,
      page_size: pagination.pageSize,
      monitor_object_id: objectId || '',
      ...(problems ? { last_scan_result_in: 'failed,locked,zero_hit,no_instance' } : {})
    };
  };

  const handleEffectiveChange = async (val: boolean, id: number) => {
    try {
      setEnableLoading(true);
      await patchMonitorPolicy(id, {
        enable: val
      });
      message.success(t(val ? 'common.started' : 'common.closed'));
      getAssetInsts(objectId);
    } finally {
      setEnableLoading(false);
    }
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getAssetInsts = async (objectId: React.Key, text?: string, problems = problemOnly) => {
    policyAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    policyAbortControllerRef.current = abortController;
    const currentRequestId = ++policyRequestIdRef.current;
    try {
      setTableLoading(true);
      setListLoadError(false);
      const params = {
        ...getParams(text, problems),
        monitor_object_id: String(objectId)
      };
      const data = await getMonitorPolicy('', params, {
        signal: abortController.signal
      });
      if (currentRequestId !== policyRequestIdRef.current) return;
      setTableData(data.items || []);
      setListLoadError(false);
      setPagination((pre) => ({
        ...pre,
        total: data.count
      }));
    } catch (error: any) {
      if (currentRequestId !== policyRequestIdRef.current) return;
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      setListLoadError(true);
    } finally {
      if (currentRequestId === policyRequestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  const getObjects = async () => {
    try {
      setTreeLoading(true);
      setTreeLoadError(false);
      const data: ObjectItem[] = await getMonitorObject({
        add_policy_count: true
      });
      setObjects(data);
      const _treeData = getTreeData(cloneDeep(data));
      setDefaultSelectObj(
        resolveMonitorObjectTreeKey(
          data,
          resolveMonitorObjectQueryId({
            searchParams,
            objects: data,
            fallback: data[0]?.id
          }),
          data[0]?.id
        )
      );
      setTreeData(_treeData);
    } catch {
      setTreeLoadError(true);
      setObjects([]);
      setTreeData([]);
    } finally {
      setTreeLoading(false);
    }
  };

  const getTreeData = (data: ObjectItem[]): TreeItem[] => {
    return buildMonitorObjectSidebarTree(data, (item) => ({
      title: (item.display_name || '--') + `(${item.policy_count})`,
      label: item.name || '--',
      key: item.id,
      icon: item.icon,
      children: []
    }));
  };

  const deleteConfirm = async (id: React.Key) => {
    setConfirmLoading(true);
    try {
      await deleteMonitorPolicy(id);
      setSelectedRowKeys((keys) => keys.filter((key) => String(key) !== String(id)));
      message.success(t('common.successfullyDeleted'));
      getAssetInsts(objectId);
    } finally {
      setConfirmLoading(false);
    }
  };

  const deleteSelectedConfirm = async () => {
    if (selectedRowKeys.length === 0) return;
    setConfirmLoading(true);
    try {
      const result = await batchDeleteMonitorPolicy(selectedRowKeys);
      const failedCount = Array.isArray(result?.failed_ids) ? result.failed_ids.length : 0;
      const succeededCount = Array.isArray(result?.succeeded_ids)
        ? result.succeeded_ids.length
        : selectedRowKeys.length - failedCount;
      if (failedCount > 0) {
        message.warning(
          t('monitor.events.batchDeletePartial', undefined, {
            succeeded: succeededCount,
            failed: failedCount
          })
        );
      } else {
        message.success(t('common.successfullyDeleted'));
      }
      setSelectedRowKeys([]);
      getAssetInsts(objectId);
    } finally {
      setConfirmLoading(false);
    }
  };

  const submitSearch = (value: string) => {
    setSearchText(value);
    setAppliedSearch(value);
    appliedSearchRef.current = value;
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    getAssetInsts(objectId, value ? '' : 'clear');
  };

  const rowSelection = {
    selectedRowKeys,
    onChange: (keys: React.Key[]) => {
      const deletableIds = new Set(
        tableData
          .filter((row) => canSelectPolicyForDelete(row, canDeletePolicies))
          .map((row) => String(row.id))
      );
      setSelectedRowKeys(keys.filter((key) => deletableIds.has(String(key))));
    },
    getCheckboxProps: (record: TableDataItem) => ({
      disabled: !canSelectPolicyForDelete(record, canDeletePolicies)
    })
  };

  const linkToStrategyDetail = (type: string, row = { id: '', name: '' }) => {
    const monitorObjId = objectId as string;
    const monitorName = findLabelById(treeData, monitorObjId) as string;
    router.push(
      buildMonitorStrategyDetailUrl(type, {
        monitorObjId,
        monitorName,
        id: row.id,
        name: row.name
      })
    );
  };

  return (
      <div className={assetStyle.asset}>
        <ResizableSidebar collapseStorageKey="monitor.event.strategy.sidebarCollapsed">
          <div className={assetStyle.assetTree}>
            <TreeSelector
              data={treeData}
              defaultSelectedKey={defaultSelectObj as string}
              loading={treeLoading}
              onNodeSelect={handleObjectChange}
            />
          </div>
        </ResizableSidebar>
        <div className={assetStyle.table}>
          <SearchActionBar
            layout="split"
            searchProps={{
              placeholder: t('monitor.events.searchStrategyName'),
              allowClear: true,
              value: searchText,
              onSearch: submitSearch,
              onChange: (e) => setSearchText(e.target.value),
            }}
            filters={(
              <Checkbox
                checked={problemOnly}
                onChange={(event) => {
                  setProblemOnly(event.target.checked);
                  getAssetInsts(objectId, '', event.target.checked);
                }}
              >
                {t('monitor.events.scanProblemsOnly')}
              </Checkbox>
            )}
            actions={(
              <div className="flex items-center gap-2">
                <Permission requiredPermissions={['Delete']}>
                  <Popconfirm
                    title={t('monitor.events.batchDeleteConfirm', undefined, {
                      count: selectedRowKeys.length
                    })}
                    okText={t('common.confirm')}
                    cancelText={t('common.cancel')}
                    okButtonProps={{ loading: confirmLoading }}
                    onConfirm={deleteSelectedConfirm}
                    disabled={selectedRowKeys.length === 0}
                  >
                    <Button danger disabled={selectedRowKeys.length === 0} loading={confirmLoading}>
                      {t('common.batchDelete')}
                    </Button>
                  </Popconfirm>
                </Permission>
                <Permission requiredPermissions={['Add']}>
                  <Button type="primary" icon={<PlusOutlined />} onClick={() => linkToStrategyDetail('add')}>
                    {t('common.new')}
                  </Button>
                </Permission>
              </div>
            )}
          />
          <div className="min-h-0 min-w-0 flex-1">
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
            <>
            {listLoadError ? (
              <Alert
                className="mb-3"
                type="error"
                showIcon
                message={t('common.loadListFailed')}
                action={(
                  <Button size="small" onClick={() => objectId && getAssetInsts(objectId)}>
                    {t('common.retry')}
                  </Button>
                )}
              />
            ) : null}
            {listLoadError && !tableData.length ? null : (
            <CustomTable
              scroll={{ x: 'max-content' }}
              columns={columns}
              dataSource={tableData}
              pagination={pagination}
              loading={tableLoading}
              rowKey="id"
              onChange={handleTableChange}
              rowSelection={rowSelection}
            ></CustomTable>
            )}
            </>
            )}
          </div>
        </div>
        <SelectAssets
          ref={instRef}
          monitorObject={objectId}
          objects={objects}
          onSuccess={onChooseAssets}
        />
        <ScanResultDrawer
          open={Boolean(scanPolicy)}
          policy={scanPolicy}
          onClose={() => setScanPolicy(null)}
        />
      </div>
  );
};
export default Strategy;
