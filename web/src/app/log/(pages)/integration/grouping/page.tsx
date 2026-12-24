'use client';
import React, { useEffect, useState, useRef } from 'react';
import { Alert, Button, message, Popconfirm } from 'antd';
import SearchActionBar from '@/components/search-action-bar';
import useApiClient from '@/utils/request';
import useLogApi from '@/app/log/api/integration';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  ModalRef,
  Organization,
  Pagination,
  TableDataItem,
  UserItem
} from '@/app/log/types';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import CustomTable from '@/components/custom-table';
import { useCommon } from '@/app/log/context/common';
import { showGroupName } from '@/app/log/utils/common';
import EditInstance from './editInstance';
import { discoverLogGroupRuleFields } from './fieldBootstrap';
import type { LogGroupFieldSource } from './fieldBootstrap';
import Permission from '@/components/permission';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { GroupInfo } from '@/app/log/types/integration';
import UserAvatar from '@/components/user-avatar';
import { userAvatarIdentity } from '@/utils/userDisplay';

const Grouping = () => {
  const { isLoading } = useApiClient();
  const { getLogStreams, deleteLogStream, getFields } = useLogApi();
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const commonContext = useCommon();
  const userList: UserItem[] = commonContext?.userList || [];
  const organizationList: Organization[] =
    commonContext?.authOrganizations || [];
  const instanceRef = useRef<ModalRef>(null);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [pageLoading, setPageLoading] = useState<boolean>(false);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [fields, setFields] = useState<string[]>([]);
  const [fieldSource, setFieldSource] =
    useState<LogGroupFieldSource>('fallback');

  const columns: ColumnItem[] = [
    {
      title: t('common.name'),
      dataIndex: 'name',
      key: 'name'
    },
    {
      title: t('log.integration.ruleDes'),
      dataIndex: 'rule',
      key: 'rule',
      render: (_, { rule }) => (
        <EllipsisWithTooltip
          className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
          text={getRuleDisplay(rule)}
        />
      )
    },
    {
      title: t('common.belongingGroup'),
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
      title: t('common.createTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      render: (val: any) => {
        return <>{convertToLocalizedTime(val, 'YYYY-MM-DD HH:mm:ss')}</>;
      }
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
      title: t('common.action'),
      key: 'action',
      dataIndex: 'action',
      width: 140,
      fixed: 'right',
      render: (_, record) => (
        <>
          <Permission requiredPermissions={['Edit']}>
            <Button
              type="link"
              className="ml-[10px]"
              onClick={() => openInstanceModal(record, 'edit')}
            >
              {t('common.edit')}
            </Button>
          </Permission>
          <Permission requiredPermissions={['Delete']}>
            <Popconfirm
              title={t('common.deleteTitle')}
              description={t('common.deleteContent')}
              okText={t('common.confirm')}
              cancelText={t('common.cancel')}
              okButtonProps={{ loading: confirmLoading }}
              onConfirm={() => deleteInstConfirm(record)}
            >
              <Button
                type="link"
                className="ml-[10px]"
                disabled={record.id === 'default'}
              >
                {t('common.remove')}
              </Button>
            </Popconfirm>
          </Permission>
        </>
      )
    }
  ];

  useEffect(() => {
    if (!isLoading) {
      getLogGroups(appliedSearch);
    }
  }, [pagination.current, pagination.pageSize]);

  useEffect(() => {
    if (!isLoading) {
      initPage();
    }
  }, [isLoading]);

  const initPage = () => {
    setPageLoading(true);
    Promise.all([
      getCollectTypeList(),
      getLogGroups(appliedSearch, 'init')
    ]).finally(() => {
      setPageLoading(false);
    });
  };

  const getRuleDisplay = (rule: GroupInfo) => {
    const { mode, conditions = [] } = rule || {};
    if (!mode) {
      return '*';
    }
    if (mode === 'OR') {
      return `${t('log.integration.anySatisfy')}${conditions.length}${t(
        'log.integration.anyOneof'
      )}`;
    }
    return `${t('log.integration.allSatisfy')}${conditions.length}${t(
      'log.integration.allRules'
    )}`;
  };

  const getCollectTypeList = async () => {
    const data = await discoverLogGroupRuleFields(getFields);
    setFields(data.fields);
    setFieldSource(data.source);
  };

  const openInstanceModal = (row: TableDataItem, type: string) => {
    instanceRef.current?.showModal({
      title: t(`common.${type}`),
      type: row.id === 'default' ? 'builtIn' : type,
      form: row
    });
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getLogGroups = async (val: string, type?: string) => {
    try {
      setTableLoading(type !== 'init');
      setListLoadError(false);
      const params = {
        page: pagination.current,
        page_size: pagination.pageSize,
        name: val || ''
      };
      const data = await getLogStreams(params);
      setTableData(data?.items || []);
      setListLoadError(false);
      setPagination((prev: Pagination) => ({
        ...prev,
        total: data?.count || 0
      }));
    } catch {
      setListLoadError(true);
    } finally {
      setTableLoading(false);
    }
  };

  const deleteInstConfirm = async (row: TableDataItem) => {
    setConfirmLoading(true);
    try {
      await deleteLogStream(row.id as number);
      message.success(t('common.successfullyDeleted'));
      onRefresh();
    } finally {
      setConfirmLoading(false);
    }
  };

  const onRefresh = () => {
    getLogGroups(appliedSearch);
  };

  const handleSearch = (val: string) => {
    setSearchText(val);
    setAppliedSearch(val);
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    getLogGroups(val);
  };

  return (
    <div className="h-full min-w-0 w-full bg-[var(--color-bg)] p-5">
      <SearchActionBar
        searchProps={{
          allowClear: true,
          enterButton: true,
          placeholder: t('common.searchPlaceHolder'),
          value: searchText,
          onChange: (e) => setSearchText(e.target.value),
          onSearch: handleSearch,
        }}
        actions={(
          <>
            <Button icon={<ReloadOutlined />} onClick={onRefresh} />
            <Permission requiredPermissions={['Add']}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => openInstanceModal({}, 'add')}
              >
                {t('common.new')}
              </Button>
            </Permission>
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
            <Button size="small" onClick={() => getLogGroups(appliedSearch)}>
              {t('common.retry')}
            </Button>
          )}
        />
      ) : null}
      {listLoadError && !tableData.length ? null : (
      <CustomTable
        scroll={{ y: 'calc(100vh - 301px)', x: 'max-content' }}
        columns={columns}
        dataSource={tableData}
        pagination={pagination}
        loading={tableLoading || pageLoading}
        rowKey="id"
        onChange={handleTableChange}
      ></CustomTable>
      )}
      <EditInstance
        ref={instanceRef}
        fields={fields}
        fieldSource={fieldSource}
        onSuccess={onRefresh}
      />
    </div>
  );
};

export default Grouping;
