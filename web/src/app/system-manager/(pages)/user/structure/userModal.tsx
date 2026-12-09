'use client';

import React, { forwardRef, useEffect, useImperativeHandle, useMemo, useState } from 'react';
import { Input, Button, Form, Spin, Select, Space, DatePicker, Drawer, Tabs, Tooltip } from 'antd';
import { EditOutlined, CheckOutlined, CloseOutlined } from '@ant-design/icons';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import usePermissions from '@/hooks/usePermissions';
import { ZONEINFO_OPTIONS, LOCALE_OPTIONS } from '@/app/system-manager/constants/userDropdowns';
import RoleTransfer from '@/app/system-manager/components/user/roleTransfer';
import { useUserModalData } from '@/app/system-manager/hooks/useUserModalData';
import {
  filterSyncedGroupsForLocalUser,
  flattenTreeSelectNodes,
  transformTreeDataForSelect,
} from '@/app/system-manager/utils/userFormUtils';
import type { TreeSelectNode } from '@/app/system-manager/utils/userFormUtils';
import UserRolePermissionTab from '@/app/system-manager/components/user/userRolePermissionTab';
import UserInstancePermissionTab from '@/app/system-manager/components/user/userInstancePermissionTab';
import { USER_NEUTRAL_CHIP, USER_PRIMARY_CHIP, USER_SECTION_TITLE } from '@/app/system-manager/components/user/userDrawerVisual';
import { TRANSFER_TREE_HEIGHT } from '@/app/system-manager/utils/roleTreeUtils';

const EMPTY_GROUP_IDS: React.Key[] = [];
const DATA_RULE_PERMISSION_PATH = '/system-manager/application/manage/data';
const USER_EDIT_DRAWER_WIDTH = 960;

function groupPath(nodes: TreeSelectNode[], target: React.Key, trail: string[] = []): string | null {
  for (const node of nodes) {
    const next = [...trail, node.title];
    if (String(node.key) === String(target)) {
      return next.join(' / ');
    }
    const nested = groupPath(node.children, target, next);
    if (nested) {
      return nested;
    }
  }
  return null;
}

interface CustomFieldDefinition {
  key: string;
  name: string;
  field_type: 'text' | 'number' | 'date';
  description?: string;
  is_enabled: boolean;
}

interface ModalProps {
  onSuccess: () => void;
  treeData: TreeDataNode[];
}

interface ModalConfig {
  type: 'add' | 'edit';
  userId?: string;
  groupKeys?: React.Key[];
  groupTreeData?: TreeSelectNode[];
}

export interface ModalRef {
  showModal: (config: ModalConfig) => void;
}

const UserModal = forwardRef<ModalRef, ModalProps>(({ onSuccess, treeData }, ref) => {
  const { t } = useTranslation();
  const { get } = useApiClient();
  const { hasPermission: hasDataRulePermission } = usePermissions(DATA_RULE_PERMISSION_PATH);
  const [customFields, setCustomFields] = useState<CustomFieldDefinition[]>([]);
  const [managerUsers, setManagerUsers] = useState<Array<{ id: string | number; username: string; display_name?: string }>>([]);
  const [managerLoading, setManagerLoading] = useState(false);
  const [activeTab, setActiveTab] = useState('basic');
  const [focusOrgId, setFocusOrgId] = useState<string>();

  const {
    formRef,
    visible,
    loading,
    roleLoading,
    isSubmitting,
    type,
    roleTreeData,
    selectedGroups,
    personalRoleIds,
    ruleAssignments,
    organizationRoleIds,
    organizationRoleSourceMap,
    userKind,
    isSyncedUser,
    currentUserId,
    showModal,
    handleCancel,
    handleConfirm,
    handleGroupChange,
    handleRoleChange,
    handleUserKindChange,
    handleReplaceApp,
    handleRemoveApp,
    handleApplyOrgRules,
    refreshRoleTree,
    ensureRoleTabData,
    canEditPlatformIdentities,
    sensitiveBehavior,
  } = useUserModalData();

  const canViewRules = hasDataRulePermission(['View']);
  const canAddRules = hasDataRulePermission(['Add']);
  const canEditRules = hasDataRulePermission(['Edit']);

  useEffect(() => {
    if (!visible) {
      return;
    }
    setActiveTab('basic');
    setFocusOrgId(undefined);
  }, [visible]);

  useEffect(() => {
    if (!visible) {
      return;
    }
    let cancelled = false;
    get('/system_mgmt/user_field/search/')
      .then((rows: CustomFieldDefinition[]) => {
        if (!cancelled) setCustomFields(Array.isArray(rows) ? rows : []);
      })
      .catch(() => {
        if (!cancelled) setCustomFields([]);
      });
    setManagerLoading(true);
    get('/system_mgmt/user/user_id_all/')
      .then((rows: Array<{ id: string | number; username: string; display_name?: string }>) => {
        if (!cancelled) setManagerUsers(Array.isArray(rows) ? rows : []);
      })
      .catch(() => {
        if (!cancelled) setManagerUsers([]);
      })
      .finally(() => {
        if (!cancelled) setManagerLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [get, visible]);

  useEffect(() => {
    if (!visible || activeTab !== 'roles') {
      return;
    }
    void ensureRoleTabData();
  }, [activeTab, ensureRoleTabData, selectedGroups, visible]);

  const filteredTreeData = useMemo(
    () => (treeData ? transformTreeDataForSelect(treeData) : []),
    [treeData]
  );

  const historicalSyncedGroupIds = useMemo(() => {
    const groupMap = new Map(flattenTreeSelectNodes(filteredTreeData).map((node) => [String(node.key), node]));
    return selectedGroups.filter((groupId) => {
      const group = groupMap.get(String(groupId));
      return group?.syncSource !== null && group?.syncSource !== undefined;
    });
  }, [filteredTreeData, selectedGroups]);

  const syncedGroupIdsKey = type === 'edit'
    ? historicalSyncedGroupIds.map(String).slice().sort().join('\0')
    : '';
  const selectableGroupTreeData = useMemo(
    () => filterSyncedGroupsForLocalUser(
      filteredTreeData,
      type === 'edit' ? historicalSyncedGroupIds : EMPTY_GROUP_IDS
    ),
    [filteredTreeData, type, syncedGroupIdsKey]
  );

  const isGroupSelectionLocked = isSyncedUser || historicalSyncedGroupIds.length > 0;
  const selectedOrgNodes = useMemo(() => {
    const groupMap = new Map(flattenTreeSelectNodes(filteredTreeData).map((node) => [String(node.key), node]));
    return selectedGroups.map((id) => groupMap.get(String(id))).filter(Boolean) as TreeSelectNode[];
  }, [filteredTreeData, selectedGroups]);

  useImperativeHandle(ref, () => ({
    showModal: (config) => showModal({
      ...config,
      groupTreeData: filteredTreeData,
    }),
  }), [filteredTreeData, showModal]);

  const renderSensitiveInput = (fieldName: string, placeholder: string) => {
    if (type === 'add') {
      return <Input placeholder={placeholder} />;
    }

    const state = sensitiveBehavior.fieldsState[fieldName];
    const mode = state?.mode;
    const isEditing = state?.isEditing;

    if (mode !== 'overwrite') {
      return <Input placeholder={placeholder} />;
    }

    return (
      <Input
        placeholder={placeholder}
        disabled={!isEditing}
        suffix={
          <Space>
            {!isEditing ? (
              <EditOutlined
                style={{ cursor: 'pointer', color: 'var(--color-primary)' }}
                onClick={() => sensitiveBehavior.handleEditClick(fieldName)}
              />
            ) : (
              <>
                <CheckOutlined
                  style={{ cursor: 'pointer', color: 'var(--color-success)' }}
                  onClick={() => sensitiveBehavior.handleConfirmEdit(fieldName)}
                />
                <CloseOutlined
                  style={{ cursor: 'pointer', color: 'var(--color-error)' }}
                  onClick={() => sensitiveBehavior.handleCancelEdit(fieldName)}
                />
              </>
            )}
          </Space>
        }
      />
    );
  };

  const fieldGridClass = 'grid grid-cols-2 gap-x-4';

  const basicFields = (
    <>
      {type === 'edit' && isSyncedUser && (
        <p className="mb-3 text-xs leading-5 text-[var(--color-text-3)]">
          {t('system.user.form.syncedContactOverwriteTip')}
        </p>
      )}
      <div className={USER_SECTION_TITLE}>{t('system.user.detail.basic')}</div>
      <div className={fieldGridClass}>
        <Form.Item
          name="username"
          label={t('system.user.form.username')}
          rules={[{ required: true, message: t('common.inputRequired') }]}
        >
          <Input
            placeholder={`${t('common.inputMsg')}${t('system.user.form.username')}`}
            disabled={type === 'edit'}
          />
        </Form.Item>
        <Form.Item
          name="lastName"
          label={t('system.user.form.lastName')}
          rules={[{ required: true, message: t('common.inputRequired') }]}
        >
          <Input placeholder={`${t('common.inputMsg')}${t('system.user.form.lastName')}`} disabled={type === 'edit' && isSyncedUser} />
        </Form.Item>
        <Form.Item
          name="email"
          label={t('system.user.form.email')}
          rules={[{ required: true, message: t('common.inputRequired') }]}
        >
          {renderSensitiveInput('email', `${t('common.inputMsg')}${t('system.user.form.email')}`)}
        </Form.Item>
        <Form.Item name="phone" label={t('system.user.form.phone')}>
          {renderSensitiveInput('phone', `${t('common.inputMsg')}${t('system.user.form.phone')}`)}
        </Form.Item>
        <Form.Item
          name="zoneinfo"
          label={t('system.user.form.zoneinfo')}
          rules={[{ required: true, message: t('common.inputRequired') }]}
        >
          <Select
            showSearch
            placeholder={`${t('common.selectMsg')}${t('system.user.form.zoneinfo')}`}
          >
            {ZONEINFO_OPTIONS.map((option) => (
              <Select.Option key={option.value} value={option.value}>
                {t(option.label)}
              </Select.Option>
            ))}
          </Select>
        </Form.Item>
        <Form.Item
          name="locale"
          label={t('system.user.form.locale')}
          rules={[{ required: true, message: t('common.inputRequired') }]}
        >
          <Select placeholder={`${t('common.selectMsg')}${t('system.user.form.locale')}`}>
            {LOCALE_OPTIONS.map((option) => (
              <Select.Option key={option.value} value={option.value}>
                {t(option.label)}
              </Select.Option>
            ))}
          </Select>
        </Form.Item>
      </div>
      <div className={`${USER_SECTION_TITLE} mt-3.5`}>{t('system.user.detail.employment')}</div>
      <div className={fieldGridClass}>
        <Form.Item name="employment_status" label={t('system.user.form.employmentStatus')} initialValue="unspecified">
          <Select
            options={[
              { value: 'unspecified', label: t('system.user.form.employmentUnspecified') },
              { value: 'employed', label: t('system.user.form.employmentEmployed') },
              { value: 'resigned', label: t('system.user.form.employmentResigned') },
            ]}
          />
        </Form.Item>
        <Form.Item
          name="manager_username"
          label={t('system.user.form.manager')}
          getValueProps={(value) => ({ value: value || undefined })}
        >
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            loading={managerLoading}
            placeholder={t('system.user.form.managerPlaceholder')}
            options={managerUsers
              .filter((user) => type !== 'edit' || String(user.id) !== String(currentUserId))
              .map((user) => ({
                value: user.username,
                label: `${user.display_name || user.username} (${user.username})`,
              }))}
          />
        </Form.Item>
        <Form.Item name="job_title" label={t('system.user.form.jobTitle')}>
          <Input />
        </Form.Item>
        <Form.Item name="job_level" label={t('system.user.form.jobLevel')}>
          <Input />
        </Form.Item>
        <Form.Item name="employee_no" label={t('system.user.form.employeeNo')}>
          <Input />
        </Form.Item>
        <Form.Item name="account_expires_at" label={t('system.user.form.accountExpiresAt')} extra={t('system.user.form.accountPermanent')}>
          <DatePicker showTime className="w-full" />
        </Form.Item>
      </div>
      {customFields.length > 0 ? (
        <>
          <div className={`${USER_SECTION_TITLE} mt-3.5`}>{t('system.user.detail.custom')}</div>
          <div className={fieldGridClass}>
            {customFields.map((field) => (
              <Form.Item key={field.key} name={['custom_fields', field.key]} label={field.name} extra={field.description}>
                {field.field_type === 'date' ? (
                  <DatePicker className="w-full" disabled={!field.is_enabled} />
                ) : (
                  <Input disabled={!field.is_enabled} />
                )}
              </Form.Item>
            ))}
          </div>
        </>
      ) : null}
    </>
  );

  return (
    <Drawer
      title={type === 'add' ? t('common.add') : t('common.edit')}
      width={USER_EDIT_DRAWER_WIDTH}
      open={visible}
      onClose={handleCancel}
      destroyOnClose
      classNames={{
        header: '!px-5 !pt-4 !pb-0 [&_.ant-drawer-title]:text-base [&_.ant-drawer-title]:font-semibold',
        body: '!px-5 !pt-3 !pb-5',
        footer: '!px-5 !py-3 border-t border-[var(--color-border-1)]',
      }}
      footer={(
        <div className="flex justify-end gap-2">
          <Button onClick={handleCancel}>{t('common.cancel')}</Button>
          <Button
            type="primary"
            onClick={() => handleConfirm(onSuccess)}
            loading={isSubmitting || loading}
          >
            {t('common.confirm')}
          </Button>
        </div>
      )}
    >
      <Spin spinning={loading}>
        <Form
          ref={formRef}
          layout="vertical"
          className="[&_.ant-form-item]:mb-3 [&_.ant-form-item-label]:pb-1 [&_.ant-form-item-label>label]:text-[13px] [&_.ant-form-item-label>label]:text-[var(--color-text-2)]"
        >
          <Tabs
            activeKey={activeTab}
            onChange={setActiveTab}
            className="[&_.ant-tabs-nav]:mb-3.5 [&_.ant-tabs-tab]:px-0 [&_.ant-tabs-tab]:text-[13px] [&_.ant-tabs-tab+.ant-tabs-tab]:ml-[22px] [&_.ant-tabs-tab-btn]:text-[13px]"
            items={[
              {
                key: 'basic',
                label: t('system.user.form.tabBasic'),
                children: basicFields,
              },
              {
                key: 'orgs',
                label: t('system.user.form.tabOrganizations'),
                children: (
                  <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-2.5">
                    {visible && (type !== 'edit' || !loading) ? (
                      <RoleTransfer
                        mode="group"
                        enableSubGroupSelect={true}
                        treeData={selectableGroupTreeData}
                        selectedKeys={selectedGroups}
                        onChange={handleGroupChange}
                        disabled={isGroupSelectionLocked}
                        titles={[
                          <>
                            {t('system.user.form.availableOrganizations')}
                            {userKind === 'normal' ? <span className="text-[var(--color-fail)]"> *</span> : null}
                          </>,
                          `${t('system.user.form.joinedOrganizations')} ${selectedOrgNodes.length}`,
                        ]}
                        targetContent={(
                          <div
                            data-testid="user-joined-orgs"
                            className="flex flex-col overflow-auto p-2"
                            style={{ height: TRANSFER_TREE_HEIGHT }}
                          >
                            {selectedOrgNodes.length === 0 ? (
                              <p className="m-0 text-xs text-[var(--color-text-3)]">{t('system.user.form.noJoinedOrganizations')}</p>
                            ) : (
                              <div className="flex flex-col gap-2">
                                {selectedOrgNodes.map((org) => {
                                  const path = groupPath(filteredTreeData, org.key) || org.title;
                                  const chipClass = `${org.syncSource != null ? USER_PRIMARY_CHIP : USER_NEUTRAL_CHIP} shrink-0 whitespace-nowrap`;
                                  const chipLabel = org.syncSource != null
                                    ? t('system.user.detail.syncedGroup')
                                    : org.isVirtual
                                      ? t('system.user.detail.virtualGroup')
                                      : t('system.user.detail.normalGroup');
                                  return (
                                    <div key={String(org.key)} className="flex min-w-0 items-center gap-1.5">
                                      <Tooltip title={path} getPopupContainer={() => document.body}>
                                        <span className="min-w-0 flex-1 truncate text-[13px] text-[var(--color-text-1)]">
                                          {path}
                                        </span>
                                      </Tooltip>
                                      <span className={chipClass}>{chipLabel}</span>
                                      <Button
                                        type="link"
                                        className="ml-auto h-auto shrink-0 p-0 text-[13px]"
                                        onClick={() => {
                                          setFocusOrgId(String(org.key));
                                          setActiveTab('instance');
                                        }}
                                      >
                                        {t('system.user.form.assignInstancePermissions')} →
                                      </Button>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        )}
                      />
                    ) : null}
                  </div>
                ),
              },
              {
                key: 'roles',
                label: t('system.user.form.tabRolePermissions'),
                children: activeTab === 'roles' ? (
                  <UserRolePermissionTab
                    userKind={userKind}
                    canEditPlatformIdentities={canEditPlatformIdentities}
                    roleTreeData={roleTreeData}
                    personalRoleIds={personalRoleIds}
                    organizationRoleIds={organizationRoleIds}
                    organizationRoleSourceMap={organizationRoleSourceMap}
                    roleLoading={roleLoading}
                    onUserKindChange={handleUserKindChange}
                    onRoleChange={handleRoleChange}
                    onRefreshRoleTree={refreshRoleTree}
                  />
                ) : null,
              },
              {
                key: 'instance',
                label: t('system.user.form.tabInstancePermissions'),
                children: activeTab === 'instance' ? (
                  <UserInstancePermissionTab
                    selectedGroups={selectedGroups}
                    treeData={filteredTreeData}
                    ruleAssignments={ruleAssignments}
                    focusOrgId={focusOrgId}
                    canViewRules={canViewRules}
                    canAddRules={canAddRules}
                    canEditRules={canEditRules}
                    onReplaceApp={handleReplaceApp}
                    onRemoveApp={handleRemoveApp}
                    onApplyOrgRules={handleApplyOrgRules}
                  />
                ) : null,
              },
            ]}
          />
        </Form>
      </Spin>
    </Drawer>
  );
});

UserModal.displayName = 'UserModal';
export default UserModal;
