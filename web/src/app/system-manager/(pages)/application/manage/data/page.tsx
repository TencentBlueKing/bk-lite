"use client";
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Popconfirm, TreeSelect } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useSearchParams } from 'next/navigation';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import SystemManagerFillTable from '@/app/system-manager/components/system-manager-fill-table';
import PermissionWrapper from "@/components/permission";
import SearchActionBar from '@/components/search-action-bar';
import UserRuleFormModal from '@/app/system-manager/components/user/userRuleFormModal';
import RuleRangeSummary from '@/app/system-manager/components/application/ruleRangeSummary';
import type { DataItem } from '@/app/system-manager/types/permission';
import { useUserInfoContext } from '@/context/userInfo';
import {
  useDataList,
  useDataModal,
  useModuleConfig,
} from '@/app/system-manager/hooks/useDataManagement';
import { describeRuleRangeEntries, moduleDisplayParts } from '@/app/system-manager/utils/ruleRange';
import { buildGroupTreeOptions, displayGroupName } from '@/app/system-manager/utils/groupDisplayName';
import { useRoleApi } from '@/app/system-manager/api/application';

const DataManagement: React.FC = () => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const id = searchParams ? searchParams.get('id') : null;
  const clientId = searchParams ? searchParams.get('clientId') : null;
  const { groups } = useUserInfoContext();
  const { getAccessibleGroups } = useRoleApi();
  const getAccessibleGroupsRef = useRef(getAccessibleGroups);
  getAccessibleGroupsRef.current = getAccessibleGroups;
  const [filterGroups, setFilterGroups] = useState(groups);
  const builtinGroupLabel = t('system.group.defaultGroup', '默认组织');
  const groupTreeOptions = useMemo(
    () => buildGroupTreeOptions(filterGroups, builtinGroupLabel),
    [builtinGroupLabel, filterGroups],
  );

  useEffect(() => {
    let cancelled = false;
    void getAccessibleGroupsRef.current().then((data) => {
      if (cancelled) {
        return;
      }
      const rows = Array.isArray(data) ? data : [];
      setFilterGroups(rows.length > 0 ? rows : groups);
    }).catch(() => {
      if (!cancelled) {
        setFilterGroups(groups);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [clientId, groups]);

  const {
    dataList,
    loading,
    currentPage,
    pageSize,
    total,
    search,
    groupId,
    fetchDataList,
    handleTableChange,
    handleSearch,
    handleGroupFilter,
    handleDelete
  } = useDataList({ clientId });

  const {
    dataModalOpen,
    selectedData,
    isEditing,
    modalLoading,
    defaultGroupId,
    showDataModal,
    handleDataModalSubmit,
    handleModalCancel,
  } = useDataModal({
    clientId,
    fetchDataList,
  });
  const { moduleConfigs, moduleConfigLoading, moduleConfigError, fetchAppModules } = useModuleConfig({ clientId });
  const [copyDraft, setCopyDraft] = useState<DataItem | null>(null);
  const [previewRule, setPreviewRule] = useState<DataItem | null>(null);
  const formRule = isEditing ? selectedData : copyDraft;
  const drawerOpen = dataModalOpen || Boolean(previewRule);

  useEffect(() => {
    void fetchAppModules();
  }, [fetchAppModules]);

  const rangeLabels = useMemo(
    () => moduleDisplayParts(moduleConfigs, { app: clientId || undefined, t }),
    [clientId, moduleConfigs, t],
  );
  const tableRows = useMemo(
    () => dataList.map((item) => ({
      ...item,
      rangeParts: moduleConfigLoading ? [] : describeRuleRangeEntries(item.rules, t, rangeLabels),
    })),
    [dataList, moduleConfigLoading, rangeLabels, t],
  );

  const openCreate = useCallback(() => {
    setCopyDraft(null);
    setPreviewRule(null);
    showDataModal();
  }, [showDataModal]);

  const openEdit = useCallback((record: DataItem) => {
    setCopyDraft(null);
    setPreviewRule(null);
    showDataModal(record);
  }, [showDataModal]);

  const openPreview = useCallback((record: DataItem) => {
    setCopyDraft(null);
    handleModalCancel();
    setPreviewRule(record);
  }, [handleModalCancel]);

  const openCopy = useCallback((record: DataItem) => {
    setPreviewRule(null);
    setCopyDraft({ ...record, name: '', description: '' });
    showDataModal();
  }, [showDataModal]);

  const closeForm = useCallback(() => {
    setCopyDraft(null);
    setPreviewRule(null);
    handleModalCancel();
  }, [handleModalCancel]);

  const columns = useMemo(() => [
    {
      title: t('system.data.ruleName', '规则名称'),
      dataIndex: 'name',
      key: 'name',
      width: 160,
      render: (name: string, record: DataItem) => (
        <button
          type="button"
          className="w-full cursor-pointer border-0 bg-transparent p-0 text-left text-[var(--color-primary)]"
          onClick={() => openPreview(record)}
        >
          <EllipsisWithTooltip
            text={name || '—'}
            className="w-full truncate"
            getPopupContainer={() => document.body}
          />
        </button>
      ),
    },
    {
      title: t('system.data.group'),
      dataIndex: 'group_name',
      key: 'group_name',
      width: 120,
      render: (_groupName: string, record: DataItem) => {
        const groupName = displayGroupName(record.group_id, record.group_name, filterGroups, builtinGroupLabel);
        return groupName ? (
          <EllipsisWithTooltip
            text={groupName}
            className="w-full truncate"
            getPopupContainer={() => document.body}
          />
        ) : (
          <span className="text-[var(--color-text-3)]">—</span>
        );
      },
    },
    {
      title: t('system.user.form.ruleRange'),
      dataIndex: 'rangeParts',
      key: 'rangeParts',
      render: (rangeParts: ReturnType<typeof describeRuleRangeEntries>, record: DataItem) => (
        moduleConfigLoading ? (
          <span className="text-[var(--color-text-3)]">{t('common.loading', '加载中')}</span>
        ) : (
        <RuleRangeSummary
          parts={rangeParts || []}
          rules={record.rules}
          emptyText={t('system.permission.noGrantScope', '未配置授权范围')}
        />
        )
      ),
    },
    {
      title: t('system.data.description'),
      dataIndex: 'description',
      key: 'description',
      width: 120,
      render: (description: string) => (
        description ? (
          <EllipsisWithTooltip
            text={description}
            className="w-full truncate"
            getPopupContainer={() => document.body}
          />
        ) : (
          <span className="text-[var(--color-text-3)]">—</span>
        )
      ),
    },
    {
      title: t('common.actions'),
      key: 'actions',
      width: 132,
      render: (_: unknown, record: DataItem) => (
        <div className="flex space-x-2">
          <PermissionWrapper requiredPermissions={['Edit']}>
            <Button
              type="link"
              onClick={() => openEdit(record)}
            >
              {t('common.edit')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Add']}>
            <Button
              type="link"
              onClick={() => openCopy(record)}
            >
              {t('common.copy')}
            </Button>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Delete']}>
            <Popconfirm
              title={t('common.delConfirm')}
              okText={t('common.delete')}
              cancelText={t('common.cancel')}
              okButtonProps={{ danger: true }}
              onConfirm={() => handleDelete(record, id)}
            >
              <Button type="link">
                {t('common.delete')}
              </Button>
            </Popconfirm>
          </PermissionWrapper>
        </div>
      ),
    },
  ], [t, openEdit, openCopy, openPreview, handleDelete, id, filterGroups, builtinGroupLabel, moduleConfigLoading]);

  return (
    <div className="flex h-full min-h-0 w-full flex-col rounded-md bg-[var(--color-bg)] p-4">
      <SearchActionBar
        key={clientId || 'none'}
        layout="split"
        scope={(
          <TreeSelect
            allowClear
            className="w-44"
            placeholder={t('system.data.group')}
            value={groupId || undefined}
            showSearch
            treeNodeFilterProp="title"
            treeData={groupTreeOptions}
            treeDefaultExpandAll
            onChange={(value) => handleGroupFilter(value || '')}
          />
        )}
        searchProps={{
          placeholder: t('system.data.searchRuleName', '搜索规则名称'),
          defaultValue: search,
          onSearch: handleSearch,
        }}
        actions={(
          <PermissionWrapper requiredPermissions={['Add']}>
            <Button
              type="primary"
              onClick={openCreate}
              icon={<PlusOutlined />}
            >
              {t('common.new')}
            </Button>
          </PermissionWrapper>
        )}
      />
      {moduleConfigError ? (
        <div className="mb-3 flex items-center gap-2 text-sm text-[var(--color-danger)]">
          <span>{t('system.permission.catalogLoadFailed', '资源目录加载失败，请重试')}</span>
          <Button size="small" onClick={() => { void fetchAppModules(); }}>
            {t('system.permission.catalogReload', '重新加载')}
          </Button>
        </div>
      ) : null}
      <SystemManagerFillTable>
        <CustomTable
          loading={loading}
          columns={columns}
          dataSource={tableRows}
          rowKey={(record) => record.id}
          pagination={{
            current: currentPage,
            pageSize: pageSize,
            total: total,
            showSizeChanger: true,
            onChange: handleTableChange,
          }}
        />
      </SystemManagerFillTable>
      <UserRuleFormModal
        open={drawerOpen}
        mode={previewRule ? 'preview' : isEditing ? 'edit' : 'create'}
        app={clientId || ''}
        appLocked
        orgLocked={false}
        orgId={(previewRule || formRule)?.group_id || defaultGroupId}
        orgName={displayGroupName(
          (previewRule || formRule)?.group_id,
          (previewRule || formRule)?.group_name,
          filterGroups,
          builtinGroupLabel,
        )}
        defaultGroupId={(previewRule || formRule)?.group_id || defaultGroupId}
        rule={previewRule || formRule}
        confirmLoading={modalLoading}
        onCancel={closeForm}
        onEdit={previewRule ? () => openEdit(previewRule) : undefined}
        onCreate={handleDataModalSubmit}
      />
    </div>
  );
};

export default DataManagement;
