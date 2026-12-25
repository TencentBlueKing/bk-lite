'use client';

import './register-object-pilot';
import React, { useEffect, useState, useRef, useMemo } from 'react';
import { Alert, Button, Switch, Popconfirm, message } from 'antd';
import { PlusOutlined, EditOutlined, DeleteOutlined } from '@ant-design/icons';
import SearchActionBar from '@/components/search-action-bar';
import SourceOriginBadge from '@/components/source-origin-badge';
import useApiClient from '@/utils/request';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  ModalRef,
  Pagination,
  TableDataItem,
  TreeItem,
  TreeSortData
} from '@/app/monitor/types';
import {
  MonitorObjectType,
  MonitorObjectItem,
  ObjectTypeFormData
} from './types';
import CustomTable from '@/components/custom-table';
import Permission from '@/components/permission';
import ObjectTypeModal from './objectTypeModal';
import ObjectModal from './objectModal';
import DisplayFieldsModal from './displayFieldsModal';
import useObjectApi from './api';
import TreeSelector from '@/app/monitor/components/treeSelector';
import ResizableSidebar from '@/components/resizable-sidebar';
import {
  buildMonitorObjectTypeSidebarTree,
  expandCloudFamilyTypeSortData,
  resolveMonitorObjectTypeSelection,
  resolveMonitorObjectTypeTreeKey
} from '@/app/monitor/utils/monitorObjectTypeSidebar';
import {
  resolveCloudFamilyTypeQueryValues,
  uniqueMonitorRecords
} from '@/app/monitor/utils/monitorObject';

const ObjectPage = () => {
  const { isLoading } = useApiClient();
  const { t } = useTranslation();
  const {
    getObjectTypes,
    getObjects,
    updateObjectTypeOrder,
    updateObjectOrder,
    updateObjectVisibility,
    deleteObject,
    deleteObjectType
  } = useObjectApi();

  const typeModalRef = useRef<ModalRef>(null);
  const objectModalRef = useRef<ModalRef>(null);
  const displayFieldsModalRef = useRef<ModalRef>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  // 对象类型相关状态
  const [typeLoading, setTypeLoading] = useState(false);
  const [typeLoadError, setTypeLoadError] = useState(false);
  const [typeList, setTypeList] = useState<MonitorObjectType[]>([]);
  const [selectedType, setSelectedType] = useState<MonitorObjectType | null>(
    null
  );
  const [defaultSelectedKey, setDefaultSelectedKey] = useState<React.Key>('');

  // 对象列表相关状态
  const [objectLoading, setObjectLoading] = useState(false);
  const [objectLoadError, setObjectLoadError] = useState(false);
  const [objectList, setObjectList] = useState<MonitorObjectItem[]>([]);
  const [objectSearchText, setObjectSearchText] = useState('');
  const [appliedObjectSearch, setAppliedObjectSearch] = useState('');
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });

  // 将对象类型列表转换为 TreeSelector 需要的数据格式
  const treeData: TreeItem[] = useMemo(
    () => buildMonitorObjectTypeSidebarTree(typeList),
    [typeList]
  );

  // 表格列配置
  const columns: ColumnItem[] = useMemo(
    () => [
      {
        title: t('monitor.object.objectName'),
        dataIndex: 'name',
        key: 'name',
        render: (_: unknown, record: TableDataItem) => (
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded flex items-center justify-center bg-[var(--color-fill-2)]">
              {record.icon ? (
                <img
                  src={`/assets/icons/${record.icon}.svg`}
                  alt={record.name}
                  className="w-6 h-6"
                  onError={(e) => {
                    (e.target as HTMLImageElement).src =
                      '/assets/icons/cc-default_默认.svg';
                  }}
                />
              ) : (
                <span className="text-sm">📦</span>
              )}
            </div>
            <span className="font-medium">
              {record.display_name || record.name}
            </span>
          </div>
        )
      },
      {
        title: t('monitor.object.objectId'),
        dataIndex: 'name',
        key: 'name',
        width: 180
      },
      {
        title: t('monitor.object.childObjectCount'),
        dataIndex: 'children_count',
        key: 'children_count',
        width: 100,
        render: (_: unknown, record: TableDataItem) => {
          const count = (record as MonitorObjectItem).children_count ?? 0;
          return (
            <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-primary)_12%,var(--color-bg))] px-1.5 text-xs font-semibold tabular-nums text-[var(--color-primary)]">
              {count}
            </span>
          );
        }
      },
      {
        title: t('monitor.object.source'),
        dataIndex: 'is_builtin',
        key: 'is_builtin',
        width: 80,
        render: (_: unknown, record: TableDataItem) => {
          const isBuiltin = (record as MonitorObjectItem).is_builtin;
          return (
            <SourceOriginBadge
              kind={isBuiltin ? 'builtin' : 'custom'}
              label={
                isBuiltin
                  ? t('monitor.object.builtin')
                  : t('monitor.object.custom')
              }
            />
          );
        }
      },
      {
        title: t('monitor.object.visible'),
        dataIndex: 'is_visible',
        key: 'is_visible',
        width: 100,
        render: (_: unknown, record: TableDataItem) => (
          <Switch
            checked={record.is_visible}
            onChange={(checked) =>
              handleVisibilityChange(record as MonitorObjectItem, checked)
            }
          />
        )
      },
      {
        title: t('common.actions'),
        key: 'action',
        dataIndex: 'action',
        width: 120,
        fixed: 'right',
        render: (_: unknown, record: TableDataItem) => {
          const isBuiltin = (record as MonitorObjectItem).is_builtin;
          return (
            <div className="flex gap-2">
              <Permission requiredPermissions={['Edit']}>
                <Button
                  type="link"
                  size="small"
                  onClick={() =>
                    displayFieldsModalRef.current?.showModal({
                      type: 'edit',
                      title: '',
                      form: record as MonitorObjectItem
                    })
                  }
                >
                  {t('monitor.object.display')}
                </Button>
              </Permission>
              <Permission requiredPermissions={['Edit']}>
                <Button
                  type="link"
                  size="small"
                  onClick={() =>
                    openObjectModal('edit', record as MonitorObjectItem)
                  }
                >
                  {t('common.edit')}
                </Button>
              </Permission>
              <Permission requiredPermissions={['Delete']}>
                <Popconfirm
                  title={t('common.delConfirm')}
                  description={t('common.delConfirmCxt')}
                  okText={t('common.confirm')}
                  cancelText={t('common.cancel')}
                  onConfirm={() =>
                    handleDeleteObject(record as MonitorObjectItem)
                  }
                  disabled={isBuiltin}
                >
                  <Button type="link" size="small" danger disabled={isBuiltin}>
                    {t('common.delete')}
                  </Button>
                </Popconfirm>
              </Permission>
            </div>
          );
        }
      }
    ],
    [t, selectedType]
  );

  // 初始化加载
  useEffect(() => {
    if (!isLoading) {
      fetchObjectTypes();
    }
  }, [isLoading]);

  // 选中类型变化时加载对象列表
  useEffect(() => {
    if (selectedType) {
      fetchObjects(selectedType.id);
    }
  }, [selectedType, pagination.current, pagination.pageSize]);

  // 对象表格拖拽排序
  const onRowDragEnd = async (newList: MonitorObjectItem[]) => {
    if (!selectedType) return;
    try {
      setObjectLoading(true);
      const lists = new Map<string, string[]>();
      for (const item of newList) {
        const originalType = item.type_id || item.type || selectedType.id;
        const list = lists.get(originalType) || [];
        list.push(item.name);
        lists.set(originalType, list);
      }
      // 按原 type 各提交一次，避免多 type 一包误改类型顺序。
      for (const [type, object_list] of lists) {
        await updateObjectOrder([{ type, object_list }]);
      }
      message.success(t('common.updateSuccess'));
      fetchObjects(selectedType.id);
    } catch {
      setObjectLoading(false);
    }
  };

  // 获取对象类型列表
  const fetchObjectTypes = async () => {
    try {
      setTypeLoading(true);
      setTypeLoadError(false);
      const data = await getObjectTypes();
      setTypeList(data || []);
      if (data?.length > 0 && !selectedType) {
        const initial =
          resolveMonitorObjectTypeSelection(
            resolveMonitorObjectTypeTreeKey(data[0].id),
            data
          ) || data[0];
        setSelectedType(initial);
        setDefaultSelectedKey(resolveMonitorObjectTypeTreeKey(data[0].id));
      }
    } catch {
      setTypeLoadError(true);
    } finally {
      setTypeLoading(false);
    }
  };

  // 获取对象列表
  const fetchObjects = async (typeId?: string) => {
    const currentTypeId = typeId || selectedType?.id;
    if (!currentTypeId) return;

    // 取消上一次请求
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    // 创建新的 AbortController
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setObjectLoading(true);
    setObjectLoadError(false);
    try {
      const typeIds = resolveCloudFamilyTypeQueryValues(currentTypeId);
      const pages = await Promise.all(
        typeIds.map((type_id) =>
          getObjects(
            {
              type_id,
              page: pagination.current,
              page_size: pagination.pageSize,
              name: appliedObjectSearch || undefined
            },
            controller.signal
          )
        )
      );
      const results = uniqueMonitorRecords(
        pages.flatMap((page) => page?.results || [])
      );
      // 请求成功且未被取消时才更新数据和关闭 loading
      if (!controller.signal.aborted) {
        setObjectList(results);
        setPagination((prev) => ({
          ...prev,
          total: results.length
        }));
        setObjectLoading(false);
      }
    } catch (error: any) {
      // 忽略取消请求的错误，不关闭 loading（让下一次请求控制）
      if (error?.name === 'CanceledError' || error?.code === 'ERR_CANCELED') {
        return;
      }
      // 其他错误时关闭 loading，并与空列表区分
      setObjectLoading(false);
      setObjectLoadError(true);
    }
  };

  // 选择对象类型
  const handleNodeSelect = (key: string) => {
    const type = resolveMonitorObjectTypeSelection(key, typeList);
    if (type) {
      // 取消上一次请求
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
      // 立即清空右侧列表并显示 loading，避免数据闪动
      setObjectList([]);
      setObjectLoading(true);
      setSelectedType(type);
      setObjectSearchText('');
      setAppliedObjectSearch('');
      setPagination((prev) => ({ ...prev, current: 1 }));
    }
  };

  // 处理拖拽排序
  const handleNodeDrag = async (sortData: TreeSortData[]) => {
    try {
      // sortData 格式: [{ type: 类型ID, object_list: [] }, ...]
      // 唯一「云」叶展开回 Tencent Cloud / Aliyun Cloud / Cloud 原 id
      await updateObjectTypeOrder(
        expandCloudFamilyTypeSortData(
          sortData,
          typeList.map((item) => item.id)
        )
      );
      message.success(t('common.updateSuccess'));
      fetchObjectTypes();
    } catch {
      fetchObjectTypes();
    }
  };

  // 打开对象类型弹窗
  const openTypeModal = (
    type: string,
    form: MonitorObjectType = {} as MonitorObjectType
  ) => {
    typeModalRef.current?.showModal({
      type,
      form,
      title:
        type === 'add'
          ? t('monitor.object.addType')
          : t('monitor.object.editType')
    });
  };

  // 打开对象弹窗
  const openObjectModal = (
    type: string,
    form: MonitorObjectItem = {} as MonitorObjectItem
  ) => {
    objectModalRef.current?.showModal({
      type,
      form: { ...form, type_id: selectedType?.id },
      title:
        type === 'add'
          ? t('monitor.object.addObject')
          : t('monitor.object.editObject')
    });
  };

  // 切换对象可见性
  const handleVisibilityChange = async (
    record: MonitorObjectItem,
    checked: boolean
  ) => {
    try {
      await updateObjectVisibility(record.id, checked);
      message.success(t('common.updateSuccess'));
      fetchObjects();
    } catch {
      message.error(t('common.operationFailed'));
    }
  };

  // 删除对象
  const handleDeleteObject = async (record: MonitorObjectItem) => {
    try {
      await deleteObject(record.id);
      message.success(t('common.delSuccess'));
      fetchObjects();
      fetchObjectTypes();
    } catch {
      message.error(t('common.operationFailed'));
    }
  };

  // 删除对象类型
  const handleDeleteType = async () => {
    if (!selectedType) return;

    if (objectList.length > 0) {
      message.warning(t('monitor.object.cannotDeleteTypeWithObjects'));
      return;
    }

    setTypeLoading(true);
    try {
      await deleteObjectType(selectedType.id);
      message.success(t('common.delSuccess'));
      // 删除后重新获取列表并选中第一个
      const data = await getObjectTypes();
      setTypeList(data || []);
      if (data?.length > 0) {
        const initial =
          resolveMonitorObjectTypeSelection(
            resolveMonitorObjectTypeTreeKey(data[0].id),
            data
          ) || data[0];
        setSelectedType(initial);
        setDefaultSelectedKey(resolveMonitorObjectTypeTreeKey(data[0].id));
      } else {
        setSelectedType(null);
        setDefaultSelectedKey('');
      }
    } catch {
      message.error(t('common.operationFailed'));
    } finally {
      setTypeLoading(false);
    }
  };

  // 表格分页变化
  const handleTableChange = (paginationInfo: Pagination) => {
    setPagination(paginationInfo);
  };

  // 搜索对象
  const handleSearchObject = (value = objectSearchText) => {
    setObjectSearchText(value);
    setAppliedObjectSearch(value);
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    fetchObjectsWithSearch(value);
  };

  // 带搜索参数的获取对象列表
  const fetchObjectsWithSearch = async (
    searchText: string,
    typeId?: string
  ) => {
    const currentTypeId = typeId || selectedType?.id;
    if (!currentTypeId) return;

    // 取消上一次请求
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    // 创建新的 AbortController
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setObjectLoading(true);
    setObjectLoadError(false);
    try {
      const typeIds = resolveCloudFamilyTypeQueryValues(currentTypeId);
      const pages = await Promise.all(
        typeIds.map((type_id) =>
          getObjects(
            {
              type_id,
              page: 1,
              page_size: pagination.pageSize,
              name: searchText || undefined
            },
            controller.signal
          )
        )
      );
      const results = uniqueMonitorRecords(
        pages.flatMap((page) => page?.results || [])
      );
      // 请求成功且未被取消时才更新数据和关闭 loading
      if (!controller.signal.aborted) {
        setObjectList(results);
        setPagination((prev) => ({
          ...prev,
          current: 1,
          total: results.length
        }));
        setObjectLoading(false);
      }
    } catch (error: any) {
      // 忽略取消请求的错误，不关闭 loading（让下一次请求控制）
      if (error?.name === 'CanceledError' || error?.code === 'ERR_CANCELED') {
        return;
      }
      // 其他错误时关闭 loading，并与空列表区分
      setObjectLoading(false);
      setObjectLoadError(true);
    }
  };

  // 操作成功回调
  const handleTypeSuccess = async (
    actionType: 'add' | 'edit',
    data: ObjectTypeFormData
  ) => {
    // 重新获取列表，显示 loading
    setTypeLoading(true);
    try {
      const list = await getObjectTypes();
      setTypeList(list || []);

      if (actionType === 'add' && data.id) {
        const newType = list?.find((item) => item.id === data.id);
        if (newType) {
          setSelectedType(newType);
          setDefaultSelectedKey(resolveMonitorObjectTypeTreeKey(newType.id));
        }
      } else if (actionType === 'edit' && data.id) {
        // 编辑：更新当前选中的对象类型信息（同步右侧标题）
        if (selectedType?.id === data.id) {
          const updatedType = list?.find((item) => item.id === data.id);
          if (updatedType) {
            setSelectedType(updatedType);
          }
        }
      }
    } finally {
      setTypeLoading(false);
    }
  };

  const handleObjectSuccess = () => {
    fetchObjects();
    fetchObjectTypes();
  };

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 overflow-hidden rounded-lg bg-[var(--color-bg)]">
      {/* 左侧对象类型列表 */}
      <ResizableSidebar collapseStorageKey="monitor.integration.object.sidebarCollapsed">
        <div className="flex h-full min-h-0 w-full flex-col overflow-hidden border-r border-[var(--color-border)] bg-[var(--color-bg)] pt-4 pb-3 pl-3">
          <div className="mb-4 flex shrink-0 items-center justify-between">
            <span className="font-semibold">
              {t('monitor.object.objectType')}
            </span>
            <div className="flex items-center gap-1">
              {selectedType && !selectedType.is_builtin ? (
                <>
                  <Permission requiredPermissions={['Edit']}>
                    <Button
                      size="small"
                      type="text"
                      icon={<EditOutlined />}
                      onClick={() => openTypeModal('edit', selectedType)}
                      title={t('monitor.object.editType')}
                    />
                  </Permission>
                  <Permission requiredPermissions={['Delete']}>
                    <Popconfirm
                      title={t('common.delConfirm')}
                      description={t('monitor.object.deleteTypeConfirm')}
                      okText={t('common.confirm')}
                      cancelText={t('common.cancel')}
                      onConfirm={handleDeleteType}
                    >
                      <Button
                        size="small"
                        type="text"
                        icon={<DeleteOutlined />}
                        title={t('monitor.object.deleteType')}
                      />
                    </Popconfirm>
                  </Permission>
                </>
              ) : null}
              <Permission requiredPermissions={['Add']}>
                <Button
                  size="small"
                  icon={<PlusOutlined />}
                  onClick={() => openTypeModal('add')}
                  title={t('monitor.object.addType')}
                />
              </Permission>
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden">
            {typeLoadError && typeList.length === 0 ? (
              <Alert
                type="error"
                showIcon
                message={t('common.loadFailed')}
                action={(
                  <Button size="small" onClick={() => void fetchObjectTypes()}>
                    {t('common.retry')}
                  </Button>
                )}
              />
            ) : (
            <TreeSelector
              data={treeData}
              defaultSelectedKey={defaultSelectedKey}
              loading={typeLoading}
              draggable
              allowParentSelect
              searchPlaceholder={t('monitor.object.searchType')}
              onNodeSelect={handleNodeSelect}
              onNodeDrag={handleNodeDrag}
            />
            )}
          </div>
        </div>
      </ResizableSidebar>

      {/* 右侧对象列表 */}
      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--color-bg)] p-4">
        <SearchActionBar
          layout="split"
          searchProps={{
            placeholder: t('monitor.object.searchObjectId'),
            value: objectSearchText,
            allowClear: true,
            onChange: (e) => setObjectSearchText(e.target.value),
            onSearch: handleSearchObject,
          }}
          searchClassName="w-60"
          actions={(
            <Permission requiredPermissions={['Add']}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => openObjectModal('add')}
              >
                {t('common.new')}
              </Button>
            </Permission>
          )}
        />

        {/* 对象表格 */}
        <div className="min-h-0 min-w-0 flex-1">
          {objectLoadError ? (
            <Alert
              className="mb-3"
              type="error"
              showIcon
              message={t('common.loadListFailed')}
              action={(
                <Button size="small" onClick={() => selectedType && void fetchObjects(selectedType.id)}>
                  {t('common.retry')}
                </Button>
              )}
            />
          ) : null}
          {objectLoadError && !objectList.length ? null : (
          <CustomTable
            columns={columns}
            dataSource={objectList}
            pagination={pagination}
            loading={objectLoading}
            rowKey="id"
            rowDraggable={true}
            expandable={{ childrenColumnName: '_no_children_' }}
            scroll={{ x: 'max-content' }}
            onRowDragEnd={onRowDragEnd}
            onChange={handleTableChange}
          />
          )}
        </div>
      </div>

      {/* 弹窗组件 */}
      <ObjectTypeModal ref={typeModalRef} onSuccess={handleTypeSuccess} />
      <ObjectModal
        ref={objectModalRef}
        typeId={selectedType?.id}
        onSuccess={handleObjectSuccess}
      />
      <DisplayFieldsModal ref={displayFieldsModalRef} />
    </div>
  );
};

export default ObjectPage;
