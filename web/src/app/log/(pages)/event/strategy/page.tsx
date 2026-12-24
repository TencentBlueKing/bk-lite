'use client';
import React, { useEffect, useState, useRef } from 'react';
import { Alert, Button, message, Switch, Popconfirm, Modal } from 'antd';
import SearchActionBar from '@/components/search-action-bar';
import useApiClient from '@/utils/request';
import useLogEventApi from '@/app/log/api/event';
import { useAlgorithmList } from '@/app/log/hooks/event';
import assetStyle from './index.module.scss';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  Pagination,
  TableDataItem,
  ListItem,
  UserItem
} from '@/app/log/types';
import CustomTable from '@/components/custom-table';
import UserAvatar from '@/components/user-avatar';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import {
  BarChartOutlined,
  FileSearchOutlined,
  PlusOutlined
} from '@ant-design/icons';
import { useScreenAwareRouter } from '@/console-layout';
import Permission from '@/components/permission';
import {
  buildStrategyDetailUrl,
  LogPolicyType
} from './policyRouteUtils';
import { useCommon } from '@/app/log/context/common';
import { userAvatarIdentity } from '@/utils/userDisplay';

const Strategy: React.FC = () => {
  const { t } = useTranslation();
  const { isLoading } = useApiClient();
  const { getPolicy, patchPolicy, deletePolicy } = useLogEventApi();
  const ALGORITHM_LIST = useAlgorithmList();
  const { convertToLocalizedTime } = useLocalizedTime();
  const commonContext = useCommon();
  const userList: UserItem[] = commonContext?.userList || [];
  const router = useScreenAwareRouter();
  const tableAbortControllerRef = useRef<AbortController | null>(null);
  const tableRequestIdRef = useRef<number>(0);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const appliedSearchRef = useRef(appliedSearch);
  const [enableLoading, setEnableLoading] = useState<boolean>(false);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [policyTypeModalOpen, setPolicyTypeModalOpen] = useState(false);
  const [selectedPolicyType, setSelectedPolicyType] =
    useState<LogPolicyType>('keyword');
  const columns: ColumnItem[] = [
    {
      title: t('common.name'),
      dataIndex: 'name',
      key: 'name'
    },
    {
      title: t('log.event.policyType'),
      dataIndex: 'alert_type',
      key: 'alert_type',
      render: (val) => (
        <>
          {ALGORITHM_LIST.find((item: ListItem) => item.value === val)?.title ||
            '--'}
        </>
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
      title: t('log.event.executionTime'),
      dataIndex: 'last_run_time',
      key: 'last_run_time',
      render: (_, { last_run_time }) => (
        <>{last_run_time ? convertToLocalizedTime(last_run_time) : '--'}</>
      )
    },
    {
      title: t('log.event.effective'),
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
            onChange={(val) => handleEffectiveChange(val, record.id)}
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
      render: (_, record) => (
        <>
          <Permission
            className="mr-[10px]"
            requiredPermissions={['Edit']}
            instPermissions={record.permission}
          >
            <Button
              type="link"
              onClick={() => linkToStrategyDetail('edit', record)}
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
              onConfirm={() => deleteConfirm(record.id)}
            >
              <Button type="link">{t('common.delete')}</Button>
            </Popconfirm>
          </Permission>
        </>
      )
    }
  ];

  useEffect(() => {
    if (isLoading) return;
    getAssetInsts();
  }, [isLoading, pagination.current, pagination.pageSize]);

  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  const cancelAllRequests = () => {
    tableAbortControllerRef.current?.abort();
  };

  const getParams = (text?: string) => {
    return {
      name: text ? '' : appliedSearchRef.current,
      page: pagination.current,
      page_size: pagination.pageSize
    };
  };

  const handleEffectiveChange = async (val: boolean, id: number) => {
    try {
      setEnableLoading(true);
      await patchPolicy({
        enable: val,
        id
      });
      message.success(t(val ? 'common.started' : 'common.closed'));
      getAssetInsts();
    } finally {
      setEnableLoading(false);
    }
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getAssetInsts = async (text?: string) => {
    tableAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    tableAbortControllerRef.current = abortController;
    const currentRequestId = ++tableRequestIdRef.current;
    try {
      setTableLoading(true);
      setListLoadError(false);
      const params = getParams(text);
      const data = await getPolicy('', params, {
        signal: abortController.signal
      });
      if (currentRequestId !== tableRequestIdRef.current) return;
      setTableData(data.items || []);
      setListLoadError(false);
      setPagination((pre) => ({
        ...pre,
        total: data.count
      }));
    } catch (error: any) {
      if (currentRequestId !== tableRequestIdRef.current) return;
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      setListLoadError(true);
    } finally {
      if (currentRequestId === tableRequestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  const deleteConfirm = async (id: number | string) => {
    setConfirmLoading(true);
    try {
      await deletePolicy(id);
      message.success(t('common.successfullyDeleted'));
      getAssetInsts();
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

  const linkToStrategyDetail = (
    type: string,
    row: { id?: string | number; name?: string; alert_type?: string } = {}
  ) => {
    router.push(
      buildStrategyDetailUrl(type, {
        id: row.id,
        name: row.name,
        alertType: row.alert_type
      })
    );
  };

  const handlePolicyTypeSelect = (alertType: LogPolicyType) => {
    setPolicyTypeModalOpen(false);
    router.push(buildStrategyDetailUrl('add', { alertType }));
  };

  const openPolicyTypeModal = () => {
    setSelectedPolicyType('keyword');
    setPolicyTypeModalOpen(true);
  };

  return (
    <div className={assetStyle.assetNoTree}>
      <div className={assetStyle.table}>
        <SearchActionBar
          searchProps={{
            allowClear: true,
            placeholder: t('common.searchPlaceHolder'),
            value: searchText,
            onChange: (e) => setSearchText(e.target.value),
            onSearch: submitSearch,
          }}
          actions={(
            <Permission requiredPermissions={['Add']}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={openPolicyTypeModal}
              >
                {t('common.new')}
              </Button>
            </Permission>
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
          scroll={{ y: 'calc(100vh - 317px)', x: 'max-content' }}
          columns={columns}
          dataSource={tableData}
          pagination={pagination}
          loading={tableLoading}
          rowKey="id"
          onChange={handleTableChange}
        ></CustomTable>
        )}
      </div>
      <Modal
        title={t('log.event.selectPolicyType')}
        open={policyTypeModalOpen}
        width={640}
        centered
        onCancel={() => setPolicyTypeModalOpen(false)}
        footer={[
          <Button key="cancel" onClick={() => setPolicyTypeModalOpen(false)}>
            {t('common.cancel')}
          </Button>,
          <Button
            key="next"
            type="primary"
            onClick={() => handlePolicyTypeSelect(selectedPolicyType)}
          >
            {t('common.next')}
          </Button>
        ]}
      >
        <div className={assetStyle.policyTypeGrid}>
          <button
            type="button"
            className={`${assetStyle.policyTypeCard} ${
              selectedPolicyType === 'keyword' ? assetStyle.selected : ''
            }`}
            onClick={() => setSelectedPolicyType('keyword')}
          >
            <div className={assetStyle.policyTypeIcon}>
              <FileSearchOutlined />
            </div>
            <div>
              <div className={assetStyle.policyTypeTitle}>
                {t('log.event.keywordAlert')}
              </div>
              <div className={assetStyle.policyTypeDesc}>
                {t('log.event.keywordAlertDes')}
              </div>
            </div>
          </button>
          <button
            type="button"
            className={`${assetStyle.policyTypeCard} ${
              selectedPolicyType === 'aggregate' ? assetStyle.selected : ''
            }`}
            onClick={() => setSelectedPolicyType('aggregate')}
          >
            <div className={assetStyle.policyTypeIcon}>
              <BarChartOutlined />
            </div>
            <div>
              <div className={assetStyle.policyTypeTitle}>
                {t('log.event.aggregationAlert')}
              </div>
              <div className={assetStyle.policyTypeDesc}>
                {t('log.event.aggregationAlertDes')}
              </div>
            </div>
          </button>
        </div>
      </Modal>
    </div>
  );
};
export default Strategy;
