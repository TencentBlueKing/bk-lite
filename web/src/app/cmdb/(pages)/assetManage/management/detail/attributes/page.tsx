'use client';

import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useState, useEffect, useMemo, useRef } from 'react';
import { Alert, Button, Modal, message, Space, Form, Input, Tag, type FormInstance } from 'antd';
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  EditOutlined,
  FolderOutlined,
} from '@ant-design/icons';
import Icon from '@/components/icon';
import AttributesModal, { type AttrModalRef } from './attributesModal';
import { attributeRows, groupAttributes } from './attributeRows';
import PublicEnumLibraryModal, { PublicEnumLibraryModalRef } from '../../list/publicEnumLibraryModal';
import CustomTable from '@/components/custom-table';
import OperateModal from '@/components/operate-modal';
import SearchActionBar from '@/components/search-action-bar';
import type { ColumnItem } from '@/types';
import { ATTR_TYPE_LIST } from '@/app/cmdb/constants/asset';
import { useTranslation } from '@/utils/i18n';
import PermissionWrapper from '@/components/permission';
import { useModelApi } from '@/app/cmdb/api';
import { useModelDetail } from '../context';
import { loadAttributeEnterpriseExtension } from '@/app/cmdb/hooks/useAttributeEnterpriseExtension';
import type {
  AttrGroup,
  AttrItem,
} from '@/app/cmdb/types/assetManage';
import { StatusToneBadge, YesNoBadge } from '@/app/cmdb/utils/statusTone';

const useAttributeEnterpriseExtension = loadAttributeEnterpriseExtension();

const getUniqueTagMeta = (uniqueType?: string, isOnly?: boolean) => {
  if (uniqueType === 'joint') {
    return { tone: 'primary' as const, textKey: 'Model.jointUnique' };
  }
  if (uniqueType === 'single' || isOnly) {
    return { tone: 'success' as const, textKey: 'Model.singleUnique' };
  }
  return { tone: 'neutral' as const, textKey: 'no' };
};

const Attributes: React.FC = () => {
  const { confirm } = Modal;
  const { t } = useTranslation();
  const modelDetail = useModelDetail();
  const attributeEnterpriseExtension = useAttributeEnterpriseExtension();

  const {
    deleteModelAttr,
    getModelAttrGroupsFullInfo,
    createModelAttrGroup,
    updateModelAttrGroup,
    deleteModelAttrGroup,
    moveModelAttrGroup,
    reorderGroupAttrs,
    moveAttrToGroup,
  } = useModelApi();

  const modelId = modelDetail?.model_id;
  const modelPermission = modelDetail?.permission || [];
const attrRef = useRef<AttrModalRef>(null);
  const publicEnumLibraryRef = useRef<PublicEnumLibraryModalRef>(null);
  const groupFormRef = useRef<FormInstance<{ group_name: string }>>(null);
  const [searchText, setSearchText] = useState<string>('');
  const [filterText, setFilterText] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState(false);
  const [tableData, setTableData] = useState<AttrItem[]>([]);
  const [groups, setGroups] = useState<AttrGroup[]>([]);
  const [groupModalVisible, setGroupModalVisible] = useState<boolean>(false);
  const [editingGroup, setEditingGroup] = useState<AttrGroup | null>(null);
  const [draggingAttr, setDraggingAttr] = useState<{
    attr: AttrItem;
    sourceGroupId: string;
  } | null>(null);

  const baseColumns: ColumnItem[] = [
    tableColumn('attr_id', 'ID', {
      width: 200,
    }),
    tableColumn('attr_name', t('name'), {
      width: 200,
    }),
    tableColumn('attr_type', t('type'), {
      width: 150,
      render: (attr_type: unknown) => {
        const typeName = ATTR_TYPE_LIST.find(
          (item) => item.id === attr_type
        )?.name;
        return <span>{typeName ? t(typeName) : '--'}</span>;
      },
    }),
    {
      title: t('editable'),
      key: 'editable',
      dataIndex: 'editable',
      width: 100,
      render: (editable: unknown) => (
        <YesNoBadge value={Boolean(editable)} />
      ),
    },
    {
      title: t('unique'),
      key: 'is_only',
      dataIndex: 'unique_display_type',
      width: 100,
      render: (_: unknown, record: AttrItem) => {
        const meta = getUniqueTagMeta(record.unique_display_type, record.is_only);
        return (
          <StatusToneBadge
            tone={meta.tone}
            label={meta.textKey === 'no' ? t('no') : t(meta.textKey)}
          />
        );
      },
    },
    {
      title: t('required'),
      key: 'is_required',
      dataIndex: 'is_required',
      width: 100,
      render: (is_required: unknown) => (
        <YesNoBadge value={Boolean(is_required)} />
      ),
    },
    {
      title: t('common.action'),
      key: 'action',
      dataIndex: 'action',
      width: 150,
      render: (_: any, record: AttrItem) => (
        <Space>
          <PermissionWrapper
            requiredPermissions={['Edit Model']}
            instPermissions={modelPermission}
          >
            <Button
              type="link"
              size="small"
              onClick={() => showAttrModal('edit', record)}
            >
              {t('common.edit')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper
            requiredPermissions={['Edit Model']}
            instPermissions={modelPermission}
          >
            <Button
              type="link"
              size="small"
              danger
              onClick={() => showDeleteConfirm({ attr_id: record.attr_id })}
            >
              {t('common.delete')}
            </Button>
          </PermissionWrapper>
        </Space>
      ),
    },
  ];
  const columns = attributeEnterpriseExtension.extendColumns(baseColumns, {
    ui: { Tag },
  });

  useEffect(() => {
    if (modelId) {
      fetchGroupsAndData();
    }
  }, [modelId]);

  const fetchGroupsAndData = async () => {
    setLoading(true);
    setLoadError(false);
    try {
      const data: any = await getModelAttrGroupsFullInfo(modelId!);
      const apiGroups = data.groups || [];
      setGroups(apiGroups);
      setTableData(attributeRows(apiGroups, data.unique_rules || []));
    } catch (error) {
      console.log(error);
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  };

  const showAttrModal = (type: string, row = {}) => {
    const title = t(
      type === 'add' ? 'Model.addAttribute' : 'Model.editAttribute'
    );
    attrRef.current?.showModal({
      title,
      type,
      attrInfo: row,
      subTitle: '',
    });
  };

  const showDeleteConfirm = (row = { attr_id: '' }) => {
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
            await deleteModelAttr(modelId!, row.attr_id);
            message.success(t('successfullyDeleted'));
            fetchGroupsAndData();
          } finally {
            resolve(true);
          }
        });
      },
    });
  };

  const showGroupModal = (group?: AttrGroup) => {
    setEditingGroup(group ?? null);
    setGroupModalVisible(true);
    setTimeout(() => {
      groupFormRef.current?.setFieldsValue({
        group_name: group?.group_name || '',
      });
    }, 0);
  };

  const closeGroupModal = () => {
    setGroupModalVisible(false);
    setEditingGroup(null);
    groupFormRef.current?.resetFields();
  };

  const handleGroupSubmit = async (continueAdd = false) => {
    try {
      const { group_name: groupName } = await groupFormRef.current.validateFields();
      if (editingGroup) {
        await updateModelAttrGroup(editingGroup.id, {
          group_name: groupName,
        });
        message.success(t('common.saveSuccess'));
      } else {
        await createModelAttrGroup({
          model_id: modelId!,
          group_name: groupName,
        });
        message.success(t('common.addSuccess'));
      }

      if (continueAdd && !editingGroup) groupFormRef.current.resetFields();
      else closeGroupModal();
      fetchGroupsAndData();
    } catch (error: any) {
      if (error?.errorFields) {
        return;
      }
      message.error(t('common.saveFailed'));
    }
  };

  const moveGroup = async (group: AttrGroup, index: number, direction: 'up' | 'down') => {
    if (index === (direction === 'up' ? 0 : groups.length - 1)) return;
    try {
      await moveModelAttrGroup(group.id, direction);
      await fetchGroupsAndData();
      message.success(t('common.updateSuccess'));
    } catch (error) {
      console.log(error);
      message.error(t('common.updateFailed'));
    }
  };

  const showDeleteGroupConfirm = (group: AttrGroup) => {
    const groupAttrs = tableData.filter(
      (attr) => attr.group_id === String(group.id)
    );

    const baseMessage = `${t('Model.deleteGroupConfirmPrefix')}"${
      modelDetail?.model_name
    }"${t('Model.deleteGroupConfirmMiddle')}"${group.display_name || group.group_name}"${t(
      'Model.deleteGroupConfirmSuffix'
    )}`;

    const deleteMessage =
      groupAttrs.length > 0
        ? `${baseMessage}\n${t('Model.deleteGroupConfirm')}`
        : baseMessage;

    confirm({
      title: t('Model.deleteAttrGroup'),
      content: deleteMessage,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      centered: true,
      okButtonProps: groupAttrs.length > 0 ? { danger: true } : undefined,
      onOk() {
        return new Promise(async (resolve) => {
          try {
            await deleteModelAttrGroup(group.id);
            message.success(t('successfullyDeleted'));
            fetchGroupsAndData();
          } finally {
            resolve(true);
          }
        });
      },
    });
  };

  const moveBetweenGroups = async (attr: AttrItem, target: AttrGroup, index: number) => {
    try {
      await moveAttrToGroup({
        model_id: modelId!,
        attr_id: attr.attr_id,
        group_name: target.group_name,
        order_id: index,
      });
      await fetchGroupsAndData();
      message.success(t('common.updateSuccess'));
    } catch (error) {
      console.log(error);
      message.error(t('common.updateFailed'));
    } finally {
      setDraggingAttr(null);
    }
  };

  const handleAttrDragEnd = async (
    group: AttrGroup,
    newData: AttrItem[] | undefined,
    targetIndex: number,
  ) => {
    if (!newData) return;

    if (draggingAttr && draggingAttr.sourceGroupId !== String(group.id)) {
      return moveBetweenGroups(draggingAttr.attr, group, targetIndex);
    }

    const otherAttrs = tableData.filter(
      (attr) => attr.group_id !== String(group.id)
    );
    setTableData([...otherAttrs, ...newData]);

    try {
      await reorderGroupAttrs({
        model_id: modelId!,
        group_name: group.group_name,
        attr_orders: newData.map((attr) => attr.attr_id),
      });
      message.success(t('common.updateSuccess'));
    } catch (error) {
      console.log(error);
      message.error(t('common.updateFailed'));
      fetchGroupsAndData();
    } finally {
      setDraggingAttr(null);
    }
  };

  const handleGroupDrop = (group: AttrGroup) => {
    if (!draggingAttr || draggingAttr.sourceGroupId === String(group.id)) return;
    if (groupedAttrs[String(group.id)]?.length) {
      setDraggingAttr(null);
      return;
    }
    moveBetweenGroups(draggingAttr.attr, group, 0);
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  };

  const onTxtClear = () => {
    setSearchText('');
    setFilterText('');
  };

  const showPublicEnumLibraryModal = (libraryId?: string) => {
    publicEnumLibraryRef.current?.showModal(libraryId);
  };

  const groupedAttrs = useMemo(
    () => groupAttributes(groups, tableData, filterText),
    [groups, tableData, filterText],
  );
  const hasTagAttr = tableData.some((attr) => attr.attr_type === 'tag');

  return (
    <div className="flex h-full min-h-0 min-w-0 w-full flex-col">
      <SearchActionBar
        layout="grouped"
        className="mb-4"
        spacing="flush"
        searchClassName="!w-60"
        searchProps={{
          placeholder: t('Model.searchAttributePlaceholder'),
          value: searchText,
          allowClear: true,
          onChange: (e) => setSearchText(e.target.value),
          onSearch: setFilterText,
          onClear: onTxtClear,
        }}
        actions={(
          <PermissionWrapper
            requiredPermissions={['Edit Model']}
            instPermissions={modelPermission}
          >
            <div className="flex flex-wrap items-center gap-2">
              <Button onClick={() => showGroupModal()}>
                {t('Model.addAttrGroup')}
              </Button>
              <Button type="primary" onClick={() => showAttrModal('add')}>
                {t('Model.addAttribute')}
              </Button>
            </div>
          </PermissionWrapper>
        )}
      />

      <div className="flex-1 overflow-y-auto">
        {loadError ? (
          <Alert
            className="mb-3"
            type="error"
            showIcon
            message={t('common.loadFailed')}
            action={(
              <Button size="small" onClick={() => fetchGroupsAndData()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {loadError && groups.length === 0 ? null : loading && groups.length === 0 ? (
          <div className="space-y-4" aria-busy="true" aria-label="loading">
            {[0, 1].map((index) => (
              <section
                key={index}
                className="overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] shadow-[0_1px_3px_rgba(0,0,0,0.03)]"
              >
                <div className="h-10 border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35" />
                <div className="space-y-2 p-3">
                  <div className="h-8 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)]" />
                  <div className="h-8 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)]" />
                  <div className="h-8 w-3/4 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)]" />
                </div>
              </section>
            ))}
          </div>
        ) : (
          groups.map((group, groupIndex) => {
            const attrs = groupedAttrs[String(group.id)] || [];
            const groupAttrCount = attrs.length;
            return (
            <section
              key={group.id}
              className="mb-4 overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] shadow-[0_1px_3px_rgba(0,0,0,0.03)]"
              onDragOver={handleDragOver}
              onDrop={(e) => {
                e.preventDefault();
                handleGroupDrop(group);
              }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35 px-4 py-2.5">
                <div className="flex items-center gap-2">
                  <FolderOutlined className="text-sm text-[var(--color-primary)]" />
                  <h2 className="m-0 text-[13px] font-semibold text-[var(--color-text-1)]">
                    {group.display_name || group.group_name}
                  </h2>
                  {groupAttrCount > 0 && (
                    <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-primary)_12%,var(--color-bg))] px-1.5 text-xs font-semibold tabular-nums text-[var(--color-primary)]">
                      {groupAttrCount}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1">
                    <PermissionWrapper
                      requiredPermissions={['Edit Model']}
                      instPermissions={modelPermission}
                    >
                      <Button
                        type="text"
                        size="small"
                        aria-label={t('common.edit')}
                        icon={<EditOutlined aria-hidden="true" style={{ fontSize: '14px' }} />}
                        onClick={() => showGroupModal(group)}
                      />
                    </PermissionWrapper>
                    <PermissionWrapper
                      requiredPermissions={['Edit Model']}
                      instPermissions={modelPermission}
                    >
                      <Button
                        type="text"
                        size="small"
                        danger
                        aria-label={t('common.delete')}
                        icon={
                          <Icon
                            type="shanchu"
                            aria-hidden="true"
                            style={{ fontSize: '18px', marginTop: '3px' }}
                          />
                        }
                        onClick={() => showDeleteGroupConfirm(group)}
                      />
                    </PermissionWrapper>
                    <PermissionWrapper
                      requiredPermissions={['Edit Model']}
                      instPermissions={modelPermission}
                    >
                      <Button
                        type="text"
                        size="small"
                        className="!px-1"
                        aria-label="Move up"
                        icon={
                          <ArrowUpOutlined
                            aria-hidden="true"
                            style={{ fontSize: '14px', fontWeight: 'bold' }}
                          />
                        }
                        disabled={groupIndex === 0}
                        onClick={() => moveGroup(group, groupIndex, 'up')}
                      />
                    </PermissionWrapper>
                    <PermissionWrapper
                      requiredPermissions={['Edit Model']}
                      instPermissions={modelPermission}
                    >
                      <Button
                        type="text"
                        size="small"
                        className="!px-1"
                        aria-label="Move down"
                        icon={
                          <ArrowDownOutlined
                            aria-hidden="true"
                            style={{ fontSize: '14px', fontWeight: 'bold' }}
                          />
                        }
                        disabled={groupIndex === groups.length - 1}
                        onClick={() => moveGroup(group, groupIndex, 'down')}
                      />
                    </PermissionWrapper>
                </div>
              </div>

              <CustomTable
                size="small"
                columns={columns}
                dataSource={attrs}
                loading={loading}
                rowKey="attr_id"
                pagination={false}
                rowDraggable={true}
                onRowDragStart={(index) => {
                  const attr = attrs[index];
                  if (attr) setDraggingAttr({ attr, sourceGroupId: String(group.id) });
                }}
                onRowDragEnd={(newData, sourceIndex, targetIndex) =>
                  handleAttrDragEnd(
                    group,
                    newData as AttrItem[],
                    targetIndex
                  )
                }
              />
            </section>
            );
          })
        )}
      </div>

      <AttributesModal
        ref={attrRef}
        attrTypeList={ATTR_TYPE_LIST}
        groups={groups}
        hasTagAttr={hasTagAttr}
        onSuccess={fetchGroupsAndData}
        onManagePublicLibrary={showPublicEnumLibraryModal}
      />

      <PublicEnumLibraryModal
        ref={publicEnumLibraryRef}
        onSuccess={() => attrRef.current?.refreshPublicLibraries()}
      />

      <OperateModal
        width={500}
        title={
          editingGroup ? t('Model.editAttrGroup') : t('Model.addAttrGroup')
        }
        visible={groupModalVisible}
        onCancel={closeGroupModal}
        footer={
          <div>
            <Button onClick={closeGroupModal}>
              {t('common.cancel')}
            </Button>
            {!editingGroup && (
              <Button
                type="primary"
                className="ml-2"
                onClick={() => handleGroupSubmit(true)}
              >
                {t('Model.continueAdd')}
              </Button>
            )}
            <Button
              type="primary"
              className="ml-2"
              onClick={() => handleGroupSubmit(false)}
            >
              {t('common.confirm')}
            </Button>
          </div>
        }
      >
        <Form ref={groupFormRef} layout="vertical" name="groupForm">
          <Form.Item
            label={t('Model.attrGroupName')}
            name="group_name"
            rules={[
              { required: true, message: t('Model.enterAttrGroupName') },
              { whitespace: true, message: t('Model.enterAttrGroupName') },
            ]}
          >
            <Input placeholder={t('Model.enterAttrGroupName')} />
          </Form.Item>
        </Form>
      </OperateModal>
    </div>
  );
};

export default Attributes;
