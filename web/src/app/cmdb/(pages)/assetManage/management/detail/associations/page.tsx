'use client';

import React, { useState, useEffect, useRef } from 'react';
import { Alert, Button, Dropdown, Modal, Switch, Tooltip, message } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import SearchActionBar from '@/components/search-action-bar';
import type { TableRowSelection } from 'antd/es/table/interface';
import CustomTable from '@/components/custom-table';
import AssociationsModal from './associationsModal';
import type { TableColumnsType } from 'antd';
import { StatusToneBadge } from '@/app/cmdb/utils/statusTone';
import { CONSTRAINT_List } from '@/app/cmdb/constants/asset';
import {
  ModelItem,
  AssoTypeItem,
  GroupItem,
} from '@/app/cmdb/types/assetManage';
import { useModelApi, useClassificationApi } from '@/app/cmdb/api';
import { useTranslation } from '@/utils/i18n';
import { deepClone } from '@/app/cmdb/utils/common';
import PermissionWrapper from '@/components/permission';
import { useModelDetail } from '../context';
import { useCommon } from '@/app/cmdb/context/common';
import { isQuickFilterOn } from '@/app/cmdb/(pages)/assetData/list/relationQuickFilter';

const { confirm } = Modal;

const Associations: React.FC = () => {
  const {
    deleteModelAssociation,
    batchDeleteModelAssociations,
    getModelAssociations,
    getModelAssociationTypes,
    setModelAssociationRequired,
    setAssociationContextLink,
    setAssociationQuickFilter,
    getModelIslandCounts,
  } = useModelApi();
  const { getClassificationList } = useClassificationApi();
  const commonContext = useCommon();
  const modelListFromContext = commonContext?.modelList || [];

  const modelDetail = useModelDetail();
  const modelId = modelDetail?.model_id;
  const modelPermission = modelDetail?.permission || [];
  const { t } = useTranslation();
  const assoRef = useRef<any>(null);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [pagination, setPagination] = useState<any>({
    current: 1,
    total: 0,
    pageSize: 20,
  });
  const [loading, setLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState(false);
  const [batchDeleting, setBatchDeleting] = useState<boolean>(false);
  const [tableData, setTableData] = useState<any[]>([]);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [modelList, setModelList] = useState<ModelItem[]>([]);
  const [assoTypeList, setAssoTypeList] = useState<AssoTypeItem[]>([]);
  const [groups, setGroups] = useState<GroupItem[]>([]);
  const [islandCounts, setIslandCounts] = useState<Record<string, number>>({});
  const columns: TableColumnsType<any> = [
    {
      title: t('name'),
      dataIndex: 'model_asst_id',
      key: 'model_asst_id',
      ellipsis: {
        showTitle: false,
      },
      render: (_, record) => {
        const assoName = `${showModelName(record.src_model_id)}_${
          assoTypeList.find((item) => item.asst_id === record.asst_id)
            ?.asst_name || '--'
        }_${showModelName(record.dst_model_id)}`;
        return (
          <a
            title={assoName}
            onClick={() =>
              showAssoModal('edit', {
                ...record,
                subTitle: assoName,
              })
            }
          >
            {assoName}
          </a>
        );
      },
    },
    {
      title: t('Model.sourceModel'),
      dataIndex: 'src_model_id',
      key: 'src_model_id',
      render: (_, { src_model_id }) => <>{showModelName(src_model_id)}</>,
    },
    {
      title: t('Model.targetModel'),
      dataIndex: 'dst_model_id',
      key: 'dst_model_id',
      render: (_, { dst_model_id }) => <>{showModelName(dst_model_id)}</>,
    },
    {
      title: t('Model.constraint'),
      dataIndex: 'mapping',
      key: 'mapping',
      render: (_, { mapping }) => (
        <>{CONSTRAINT_List.find((item) => item.id === mapping)?.name || '--'}</>
      ),
    },
    {
      title: (
        <Tooltip title={t('Model.quickFilterHint')}>
          <span>{t('Model.quickFilter')}</span>
        </Tooltip>
      ),
      dataIndex: 'quick_filter',
      key: 'quick_filter',
      width: 110,
      render: (_, record) => (
        <PermissionWrapper requiredPermissions={['Edit Model']} instPermissions={modelPermission}>
          <Switch
            checked={isQuickFilterOn(record.quick_filter)}
            onChange={(checked) => updateQuickFilter(record, checked)}
          />
        </PermissionWrapper>
      ),
    },
    {
      title: t('Governance.requiredRelation'),
      dataIndex: 'required',
      key: 'required',
      width: 90,
      render: (_, record) => (
        <PermissionWrapper requiredPermissions={['Edit Model']} instPermissions={modelPermission}>
          <Switch
            checked={record.required === true}
            onChange={(checked) => updateRequired(record, checked)}
          />
        </PermissionWrapper>
      ),
    },
    {
      title: (
        <Tooltip title={t('Governance.islandSourceHint')}>
          <span>{t('Governance.islandCount')}</span>
        </Tooltip>
      ),
      dataIndex: 'island_count',
      key: 'island_count',
      width: 110,
      render: (_, record) => {
        if (record.required !== true) {
          return <span className="text-[var(--color-text-3)]">{t('Governance.notChecked')}</span>;
        }
        return <span>{islandCounts[record.model_asst_id] || 0}</span>;
      },
    },
    {
      title: t('type'),
      key: 'asst_id',
      dataIndex: 'asst_id',
      render: (_, { asst_id }) => {
        return (
          <>
            <StatusToneBadge
              tone="primary"
              label={(() => {
                const matched = assoTypeList.find((item) => item.asst_id === asst_id);
                return matched ? `${matched.asst_name}(${asst_id})` : '--';
              })()}
            />
          </>
        );
      },
    },
    {
      title: t('common.actions'),
      key: 'action',
      render: (_, record) => {
        const contextLink = record.context_link === 'include' || record.context_link === 'exclude'
          ? record.context_link
          : 'follow';
        return (
          <>
            {modelId === 'application' ? (
              <PermissionWrapper
                requiredPermissions={['Edit Model']}
                instPermissions={modelPermission}
              >
                <Dropdown
                  menu={{
                    selectable: true,
                    selectedKeys: [contextLink],
                    items: [
                      {
                        key: 'follow',
                        label: t('Model.ciContextFollow'),
                        onClick: () => updateContextLink(record.model_asst_id, 'follow'),
                      },
                      {
                        key: 'include',
                        label: t('Model.ciContextInclude'),
                        onClick: () => updateContextLink(record.model_asst_id, 'include'),
                      },
                      {
                        key: 'exclude',
                        label: t('Model.ciContextExclude'),
                        onClick: () => updateContextLink(record.model_asst_id, 'exclude'),
                      },
                    ],
                  }}
                >
                  <Button type="link">{t('Model.ciContextMore')}</Button>
                </Dropdown>
              </PermissionWrapper>
            ) : null}
            <PermissionWrapper
              requiredPermissions={['Edit Model']}
              instPermissions={modelPermission}
            >
              <Button
                type="link"
                danger
                onClick={() => showDeleteConfirm(record.model_asst_id)}
              >
                {t('common.delete')}
              </Button>
            </PermissionWrapper>
          </>
        );
      },
    },
  ];

  useEffect(() => {
    if (modelId && modelListFromContext.length > 0) {
      getInitData();
    }
  }, [
    pagination?.current,
    pagination?.pageSize,
    modelId,
    modelListFromContext,
  ]);

  const showAssoModal = (type: string, row = { subTitle: '' }) => {
    const title = t(
      type === 'add' ? 'Model.addAssociations' : 'Model.checkAssociations'
    );
    const assorow = type === 'add' ? { src_model_id: modelId } : row;
    const subTitle = row.subTitle;
    assoRef.current?.showModal({
      title,
      type,
      assoInfo: assorow,
      subTitle,
    });
  };

  const showModelName = (id: string) => {
    return modelList.find((item) => item.model_id === id)?.model_name || '--';
  };

  const showDeleteConfirm = (id: string) => {
    confirm({
      title: t('common.delConfirm'),
      content: t('common.delConfirmCxt'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk() {
        return new Promise(async (resolve) => {
          try {
            await deleteModelAssociation(id);
            message.success(t('successfullyDeleted'));
            if (pagination.current > 1 && tableData.length === 1) {
              pagination.current--;
            }
            fetchData();
          } finally {
            resolve(true);
          }
        });
      },
    });
  };

  const showBatchDeleteConfirm = () => {
    if (!selectedRowKeys.length) {
      return;
    }
    confirm({
      title: t('common.delConfirm'),
      content: t('Model.batchDeleteAssociationsConfirm', undefined, {
        count: selectedRowKeys.length,
      }),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk() {
        return new Promise(async (resolve) => {
          try {
            setBatchDeleting(true);
            const result = await batchDeleteModelAssociations(selectedRowKeys as string[]);
            const successCount = Number(result?.success_count || 0);
            const failedCount = Number(result?.failed_count || 0);
            if (failedCount === 0) {
              message.success(
                t('Model.batchDeleteAssociationsAllSuccess', undefined, {
                  successCount,
                })
              );
            } else {
              const firstReason = result?.failed_items?.[0]?.reason || t('common.operationFailed');
              message.warning(
                t('Model.batchDeleteAssociationsPartialResult', undefined, {
                  successCount,
                  failedCount,
                  reason: firstReason,
                })
              );
            }
            setSelectedRowKeys([]);
            if (pagination.current > 1 && successCount >= tableData.length) {
              pagination.current--;
            }
            fetchData();
          } finally {
            setBatchDeleting(false);
            resolve(true);
          }
        });
      },
    });
  };

  const rowSelection: TableRowSelection<any> = {
    selectedRowKeys,
    onChange: (keys) => setSelectedRowKeys(keys),
  };

  const onSearchTxtChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setSearchText(e.target.value);
  };

  const onTxtPressEnter = (value?: string) => {
    const next = typeof value === 'string' ? value : searchText;
    setSearchText(next);
    setAppliedSearch(next);
    setPagination((prev: any) => ({ ...prev, current: 1 }));
  };

  const onTxtClear = () => {
    setSearchText('');
    setAppliedSearch('');
    setPagination((prev: any) => ({ ...prev, current: 1 }));
  };

  const handleTableChange = (pagination = {}) => {
    setPagination(pagination);
  };

  const loadIslandCounts = async () => {
    if (!modelId) return;
    const counts = await getModelIslandCounts(modelId);
    setIslandCounts(counts || {});
  };

  const updateContextLink = async (
    modelAsstId: string,
    contextLink: 'follow' | 'include' | 'exclude',
  ) => {
    try {
      await setAssociationContextLink(modelAsstId, contextLink);
      message.success(t('successfullyModified'));
      await fetchData();
    } catch {
      // 请求层已提示失败
    }
  };

  const updateQuickFilter = async (record: { model_asst_id: string }, quickFilter: boolean) => {
    const previous = tableData;
    setTableData((rows) => rows.map((row) => (
      row.model_asst_id === record.model_asst_id ? { ...row, quick_filter: quickFilter } : row
    )));
    try {
      await setAssociationQuickFilter(record.model_asst_id, quickFilter);
    } catch {
      setTableData(previous);
    }
  };

  const updateRequired = async (record: { model_asst_id: string }, required: boolean) => {
    const previous = tableData;
    setTableData((rows) => rows.map((row) => (
      row.model_asst_id === record.model_asst_id ? { ...row, required } : row
    )));
    try {
      await setModelAssociationRequired(modelId!, { model_asst_id: record.model_asst_id, required });
      await loadIslandCounts();
    } catch {
      setTableData(previous);
    }
  };

  const fetchData = async () => {
    setLoading(true);
    try {
      const data = await getModelAssociations(modelId!);
      setTableData(data);
      setLoadError(false);
      await loadIslandCounts();
    } catch {
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  };

  const updateAssoList = () => {
    fetchData();
  };

  const getInitData = () => {
    const getAssoTypeList = getModelAssociationTypes();
    const fetchAssoData = getModelAssociations(modelId!);
    const getCroupList = getClassificationList();
    setLoading(true);
    setLoadError(false);
    Promise.all([getAssoTypeList, fetchAssoData, getCroupList])
      .then((res) => {
        const assoTypeData: AssoTypeItem[] = res[0];
        const assoTableData: AssoTypeItem[] = res[1];
        const groupData: GroupItem[] = res[2];
        const _groups = deepClone(groupData).map((item: GroupItem) => ({
          ...item,
          list: [],
        }));
        modelListFromContext.forEach((modelItem: ModelItem) => {
          const target = _groups.find(
            (item: GroupItem) =>
              item.classification_id === modelItem.classification_id
          );
          if (target) {
            target.list.push(modelItem);
          }
        });
        setGroups(_groups);
        setAssoTypeList(assoTypeData);
        setModelList(modelListFromContext);
        setTableData(assoTableData);
        loadIslandCounts().catch(() => setIslandCounts({}));
        pagination.total = res[1].length || 0;
        setPagination(pagination);
      })
      .catch(() => {
        setLoadError(true);
      })
      .finally(() => {
        setLoading(false);
      });
  };

  return (
    <div className="min-w-0 w-full">
      <div>
        <Alert className="mb-4" type="info" showIcon message={t('Governance.relationTip')} />
        {modelId === 'application' ? (
          <Alert className="mb-4" type="info" showIcon message={t('Model.ciContextHint')} />
        ) : null}
        <SearchActionBar
          layout="split"
          className="mb-4"
          spacing="flush"
          searchClassName="!w-[240px]"
          searchProps={{
            placeholder: t('Model.relationSearchPlaceholder'),
            value: searchText,
            allowClear: true,
            onChange: onSearchTxtChange,
            onSearch: onTxtPressEnter,
            onClear: onTxtClear,
          }}
          actions={(
            <PermissionWrapper
              requiredPermissions={['Edit Model']}
              instPermissions={modelPermission}
            >
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  danger
                  disabled={!selectedRowKeys.length}
                  loading={batchDeleting}
                  onClick={showBatchDeleteConfirm}
                >
                  {t('common.batchDelete')}
                  {selectedRowKeys.length > 0 ? `(${selectedRowKeys.length})` : ''}
                </Button>
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => showAssoModal('add')}
                >
                  {t('common.new')}
                </Button>
              </div>
            </PermissionWrapper>
          )}
        />
        {loadError ? (
          <Alert
            className="mb-3"
            type="error"
            showIcon
            message={t('common.loadListFailed')}
            action={(
              <Button size="small" onClick={() => getInitData()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {loadError && !tableData.length ? null : (
        <CustomTable
          size="middle"
          scroll={{ y: 'calc(100vh - 321px)' }}
          columns={columns}
          dataSource={tableData.filter((record) => {
            const keyword = appliedSearch.trim().toLowerCase();
            if (!keyword) return true;
            const assoName = `${showModelName(record.src_model_id)}_${
              assoTypeList.find((item) => item.asst_id === record.asst_id)
                ?.asst_name || ''
            }_${showModelName(record.dst_model_id)}`;
            return [
              record.model_asst_id,
              record.src_model_id,
              record.dst_model_id,
              record.asst_id,
              assoName,
              showModelName(record.src_model_id),
              showModelName(record.dst_model_id),
            ]
              .filter(Boolean)
              .join(' ')
              .toLowerCase()
              .includes(keyword);
          })}
          pagination={pagination}
          loading={loading}
          rowKey="model_asst_id"
          rowSelection={rowSelection}
          onChange={handleTableChange}
        ></CustomTable>
        )}
      </div>
      <AssociationsModal
        ref={assoRef}
        constraintList={CONSTRAINT_List}
        allModelList={modelList}
        assoTypeList={assoTypeList}
        groups={groups}
        onSuccess={updateAssoList}
      />
    </div>
  );
};

export default Associations;
