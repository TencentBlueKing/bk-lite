'use client';
import './register-group-pilot';
import React, { useEffect, useState, useRef, useMemo } from 'react';
import { Alert, Button, Popconfirm, Space } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import SearchActionBar from '@/components/search-action-bar';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import useIntegrationApi from '@/app/monitor/api/integration';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  TreeItem,
  ModalRef,
  Organization,
  Pagination,
  ObjectItem,
  TableDataItem
} from '@/app/monitor/types';
import { RuleInfo } from '@/app/monitor/types/integration';
import CustomTable from '@/components/custom-table';
import RuleModal from './ruleModal';
import { useCommon } from '@/app/monitor/context/common';
import TreeSelector from '@/app/monitor/components/treeSelector';
import DeleteRule from './deleteRuleModal';
import { showGroupName } from '@/app/monitor/utils/common';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import Permission from '@/components/permission';
import { cloneDeep } from 'lodash';
import ResizableSidebar from '@/components/resizable-sidebar';
import { useMonitorObjectQuery } from '@/app/monitor/hooks/useMonitorObjectQuery';
import {
  resolveMonitorObjectQueryId,
  resolveMonitorObjectTreeKey
} from '@/app/monitor/utils/monitorObjectQuery';
import { buildMonitorObjectSidebarTree } from '@/app/monitor/utils/monitorObject';

const GroupPage = () => {
  const { isLoading } = useApiClient();
  const { getMonitorObject } = useMonitorApi();
  const { getInstanceGroupRule } = useIntegrationApi();
  const { t } = useTranslation();
  const commonContext = useCommon();
  const authList = useRef(commonContext?.authOrganizations || []);
  const organizationList: Organization[] = authList.current;
  const ruleRef = useRef<ModalRef>(null);
  const deleteModalRef = useRef<ModalRef>(null);
  const ruleAbortControllerRef = useRef<AbortController | null>(null);
  const ruleRequestIdRef = useRef<number>(0);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const [ruleLoading, setRuleLoading] = useState<boolean>(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [treeLoading, setTreeLoading] = useState<boolean>(false);
  const [treeLoadError, setTreeLoadError] = useState(false);
  const [treeData, setTreeData] = useState<TreeItem[]>([]);
  const [ruleList, setRuleList] = useState<RuleInfo[]>([]);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const appliedSearchRef = useRef(appliedSearch);
  const [objects, setObjects] = useState<ObjectItem[]>([]);
  const [objectId, setObjectId] = useState<React.Key>('');
  const [defaultSelectObj, setDefaultSelectObj] = useState<React.Key>('');
  const { syncObjectId, searchParams } = useMonitorObjectQuery();

  const columns = useMemo(() => {
    const columnItems: ColumnItem[] = [
      {
        title: t('monitor.integrations.ruleName'),
        dataIndex: 'name',
        key: 'name'
      },
      {
        title: t('monitor.integrations.objectType'),
        dataIndex: 'monitor_object',
        key: 'monitor_object',
        width: 180,
        render: (_, { monitor_object }) => (
          <EllipsisWithTooltip
            className="max-w-full overflow-hidden text-ellipsis whitespace-nowrap text-[var(--color-text-2)]"
            text={getObjectTypeName(monitor_object)}
          />
        )
      },
      {
        title: t('monitor.integrations.ruleDescription'),
        dataIndex: 'rule',
        key: 'rule',
        render: (_, record: any) => {
          const count = record.rule?.filter?.length || 0;
          return (
            <>
              {t('monitor.integrations.exactMatch')}
              {count}
              {t('monitor.integrations.rulesCount')}
            </>
          );
        }
      },
      {
        title: t('monitor.group'),
        dataIndex: 'organizations',
        key: 'organizations',
        render: (_, { organizations }) => (
          <EllipsisWithTooltip
            className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
            text={showGroupName(organizations, organizationList)}
          />
        )
      },
      {
        title: t('common.action'),
        key: 'action',
        dataIndex: 'action',
        width: 150,
        fixed: 'right',
        render: (_, record: TableDataItem) => (
          <Space>
            <Permission
              requiredPermissions={['Edit']}
              instPermissions={record.permission}
            >
              <Button type="link" onClick={() => openRuleModal('edit', record)}>
                {t('common.edit')}
              </Button>
            </Permission>
            <Permission
              requiredPermissions={['Delete']}
              instPermissions={record.permission}
            >
              <Popconfirm
                title={t('common.deleteTitle')}
                description={t('monitor.integrations.deleteRuleTips')}
                okText={t('common.confirm')}
                cancelText={t('common.cancel')}
                onConfirm={() => showDeleteConfirm(record as RuleInfo)}
              >
                <Button type="link" danger>{t('common.delete')}</Button>
              </Popconfirm>
            </Permission>
          </Space>
        )
      }
    ];
    return columnItems;
  }, [objects, objectId, t, organizationList]);

  useEffect(() => {
    if (!isLoading) {
      getObjects();
    }
  }, [isLoading]);

  useEffect(() => {
    if (objectId) {
      getRuleList(objectId);
    }
  }, [objectId, pagination.current, pagination.pageSize]);

  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  const cancelAllRequests = () => {
    ruleAbortControllerRef.current?.abort();
  };

  const handleObjectChange = (id: string) => {
    cancelAllRequests();
    setRuleList([]);
    setListLoadError(false);
    setObjectId(id);
    syncObjectId(id);
    setPagination((prev) => ({
      ...prev,
      current: 1
    }));
  };

  const openRuleModal = (type: string, row = {}) => {
    const title: string = t(
      type === 'add'
        ? 'monitor.integrations.addRule'
        : 'monitor.integrations.editRule'
    );
    ruleRef.current?.showModal({
      title,
      type,
      form: row
    });
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getRuleList = async (objectId: React.Key, type?: string) => {
    ruleAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    ruleAbortControllerRef.current = abortController;
    const currentRequestId = ++ruleRequestIdRef.current;
    try {
      setRuleLoading(type !== 'timer');
      const params: any = {
        monitor_object_id: objectId === 'all' ? '' : objectId,
        page: pagination.current,
        page_size: pagination.pageSize,
        name: type === 'clear' ? '' : appliedSearchRef.current
      };
      const data = await getInstanceGroupRule(params, {
        signal: abortController.signal
      });
      if (currentRequestId !== ruleRequestIdRef.current) return;
      setRuleList(data?.items || []);
      setListLoadError(false);
      setPagination((prev: Pagination) => ({
        ...prev,
        total: data?.count || 0
      }));
    } catch (error: any) {
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      if (currentRequestId === ruleRequestIdRef.current) {
        setListLoadError(true);
      }
    } finally {
      if (currentRequestId === ruleRequestIdRef.current) {
        setRuleLoading(false);
      }
    }
  };

  const getObjects = async (type?: string) => {
    try {
      setTreeLoading(type !== 'timer');
      if (type !== 'timer') setTreeLoadError(false);
      const params = {
        name: ''
      };
      const data = await getMonitorObject(params);
      setObjects(data);
      const _treeData = getTreeData(cloneDeep(data));
      setTreeData(_treeData);
      setTreeLoadError(false);
      setDefaultSelectObj(
        resolveMonitorObjectTreeKey(
          data,
          resolveMonitorObjectQueryId({
            searchParams,
            objects: data,
            allowAll: true,
            fallback: 'all'
          }),
          'all'
        )
      );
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
    const tree = buildMonitorObjectSidebarTree(
      data,
      (item) => ({
        title: item.display_name || '--',
        label: item.name || '--',
        key: item.id,
        icon: item.icon,
        children: []
      }),
      { attachCloudDerivatives: false }
    );
    return [
      {
        title: t('common.all'),
        key: 'all',
        children: []
      },
      ...tree
    ];
  };

  const operateRule = (value?: string) => {
    const next = typeof value === 'string' ? value : appliedSearchRef.current;
    setSearchText(next);
    setAppliedSearch(next);
    appliedSearchRef.current = next;
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    getRuleList(objectId, next ? undefined : 'clear');
  };

  const refreshRules = () => {
    getRuleList(objectId);
  };

  const getObjectTypeName = (monitorObjectId: number) => {
    const obj = objects.find((item) => item.id === monitorObjectId);
    if (!obj) return '--';
    return `${obj.display_type || '--'}/${obj.display_name || '--'}`;
  };

  const showDeleteConfirm = (row: RuleInfo) => {
    deleteModalRef.current?.showModal({
      title: t('common.prompt'),
      form: row as Record<string, unknown>,
      type: 'delete'
    });
  };

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 overflow-hidden rounded-lg bg-[var(--color-bg)]">
      <ResizableSidebar collapseStorageKey="monitor.integration.group.sidebarCollapsed">
        <div className="flex h-full min-h-0 w-full flex-col overflow-y-auto overflow-x-hidden border-r border-[var(--color-border)] bg-[var(--color-bg)] pt-4 pb-3 pl-3">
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
            showAllMenu
            data={treeData}
            defaultSelectedKey={defaultSelectObj as string}
            onNodeSelect={handleObjectChange}
            loading={treeLoading}
          />
          )}
        </div>
      </ResizableSidebar>
      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--color-bg)] p-4">
        <SearchActionBar
          layout="split"
          searchProps={{
            placeholder: t('monitor.integrations.searchRuleName'),
            value: searchText,
            allowClear: true,
            onChange: (e) => setSearchText(e.target.value),
            onSearch: operateRule,
          }}
          actions={(
            <Permission requiredPermissions={['Add']}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => openRuleModal('add')}
                disabled={objectId === 'all'}
              >
                {t('common.new')}
              </Button>
            </Permission>
          )}
        />
        <div className="min-h-0 min-w-0 flex-1">
          {listLoadError ? (
            <Alert
              className="mb-3"
              type="error"
              showIcon
              message={t('common.loadListFailed')}
              action={(
                <Button size="small" onClick={() => getRuleList(objectId)}>
                  {t('common.retry')}
                </Button>
              )}
            />
          ) : null}
          {listLoadError && !ruleList.length ? null : (
          <CustomTable
            scroll={{ x: 'max-content' }}
            columns={columns}
            dataSource={ruleList}
            pagination={pagination}
            loading={ruleLoading}
            rowKey="id"
            onChange={handleTableChange}
          />
          )}
        </div>
      </div>
      <RuleModal
        ref={ruleRef}
        monitorObject={objectId}
        groupList={organizationList}
        objects={objects}
        onSuccess={refreshRules}
      />
      <DeleteRule ref={deleteModalRef} onSuccess={refreshRules} />
    </div>
  );
};

export default GroupPage;
