'use client';

import React, { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { Input, Button, Form, Spin, Select, Space, DatePicker, Drawer, Tabs } from 'antd';
import { CheckOutlined, CloseOutlined, EditOutlined, ExclamationCircleOutlined } from '@ant-design/icons';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import usePermissions from '@/hooks/usePermissions';
import { ZONEINFO_OPTIONS, LOCALE_OPTIONS } from '@/app/system-manager/constants/userDropdowns';
import RoleTransfer from '@/app/system-manager/components/user/roleTransfer';
import { useUserModalData } from '@/app/system-manager/hooks/useUserModalData';
import {
  disableSyncedGroupSelection,
  filterSyncedGroupsForLocalUser,
  flattenTreeSelectNodes,
  transformTreeDataForSelect,
} from '@/app/system-manager/utils/userFormUtils';
import type { TreeSelectNode } from '@/app/system-manager/utils/userFormUtils';
import UserRolePermissionTab from '@/app/system-manager/components/user/userRolePermissionTab';
import UserInstancePermissionTab from '@/app/system-manager/components/user/userInstancePermissionTab';
import CompactEmptyState from '@/components/compact-empty-state';
import { USER_EDIT_DRAWER_WIDTH, USER_FORM_NOTICE, USER_FORM_NOTICE_ICON, USER_SECTION_TITLE, orgKindChipClass, orgKindOf } from '@/app/system-manager/components/user/userDrawerVisual';

const EMPTY_GROUP_IDS: React.Key[] = [];
const DATA_RULE_PERMISSION_PATH = '/system-manager/application/manage/data';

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

  const groupNodeById = useMemo(
    () => new Map(flattenTreeSelectNodes(filteredTreeData).map((node) => [String(node.key), node])),
    [filteredTreeData]
  );

  const historicalSyncedGroupIds = useMemo(() => {
    return selectedGroups.filter((groupId) => {
      const group = groupNodeById.get(String(groupId));
      return group?.syncSource !== null && group?.syncSource !== undefined;
    });
  }, [groupNodeById, selectedGroups]);

  const lockedSourceGroupIdsRef = useRef<{ captured: boolean; ids: React.Key[] }>({ captured: false, ids: [] });

  useEffect(() => {
    if (!visible) {
      lockedSourceGroupIdsRef.current = { captured: false, ids: [] };
      return;
    }
    if (!isSyncedUser || loading || lockedSourceGroupIdsRef.current.captured) {
      return;
    }
    lockedSourceGroupIdsRef.current = { captured: true, ids: historicalSyncedGroupIds };
  }, [visible, isSyncedUser, loading, historicalSyncedGroupIds]);

  const syncedGroupIdsKey = type === 'edit'
    ? historicalSyncedGroupIds.map(String).slice().sort().join('\0')
    : '';
  const selectableGroupTreeData = useMemo(() => {
    const visibleGroups = filterSyncedGroupsForLocalUser(
      filteredTreeData,
      type === 'edit' ? historicalSyncedGroupIds : EMPTY_GROUP_IDS
    );
    return isSyncedUser ? disableSyncedGroupSelection(visibleGroups) : visibleGroups;
  }, [filteredTreeData, type, syncedGroupIdsKey, isSyncedUser]);

  const isGroupSelectionLocked = !isSyncedUser && historicalSyncedGroupIds.length > 0;

  const handleOrganizationChange = (nextGroupIds: React.Key[]) => {
    if (!isSyncedUser) {
      void handleGroupChange(nextGroupIds);
      return;
    }
    const lockedIds = lockedSourceGroupIdsRef.current.ids;
    const lockedIdSet = new Set(lockedIds.map(String));
    const merged = [
      ...lockedIds,
      ...nextGroupIds.filter((groupId) => {
        if (lockedIdSet.has(String(groupId))) {
          return false;
        }
        const group = groupNodeById.get(String(groupId));
        return group?.syncSource == null;
      }),
    ];
    const seen = new Set<string>();
    const deduped = merged.filter((groupId) => {
      const key = String(groupId);
      if (seen.has(key)) {
        return false;
      }
      seen.add(key);
      return true;
    });
    void handleGroupChange(deduped);
  };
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
        <p className={USER_FORM_NOTICE}>
          <ExclamationCircleOutlined aria-hidden className={USER_FORM_NOTICE_ICON} />
          <span>{t('system.user.form.syncedContactOverwriteTip')}</span>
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
        wrapper: '!shadow-none',
        content: '!overflow-hidden',
        header: '!px-6 !pt-4 !pb-0 [&_.ant-drawer-title]:text-base [&_.ant-drawer-title]:font-semibold',
        body: '!px-6 !pt-3 !pb-5 flex min-h-0 flex-col !overflow-hidden',
        footer: '!px-6 !py-3 border-t border-[var(--color-border-1)]',
      }}
      footer={(
        <div className="flex justify-end gap-2">
          <Button onClick={handleCancel}>{t('common.cancel')}</Button>
          <Button
            type="primary"
            onClick={async () => {
              try {
                await formRef.current?.validateFields();
              } catch {
                setActiveTab('basic');
              }
              await handleConfirm(onSuccess, {
                onMissingRole: () => setActiveTab('roles'),
              });
            }}
            loading={isSubmitting || loading}
          >
            {t('common.confirm')}
          </Button>
        </div>
      )}
    >
      <Spin spinning={loading} wrapperClassName="flex h-full min-h-0 flex-1 flex-col overflow-hidden [&_.ant-spin-container]:flex [&_.ant-spin-container]:h-full [&_.ant-spin-container]:min-h-0 [&_.ant-spin-container]:flex-1 [&_.ant-spin-container]:flex-col [&_.ant-spin-container]:overflow-hidden">
        <Form
          ref={formRef}
          layout="vertical"
          className="flex h-full min-h-0 flex-1 flex-col overflow-hidden [&_.ant-form-item]:mb-3 [&_.ant-form-item-label]:pb-2 [&_.ant-form-item-label>label]:text-[var(--color-text-2)]"
        >
          <Tabs
            activeKey={activeTab}
            onChange={setActiveTab}
            className="flex h-full min-h-0 flex-1 flex-col overflow-hidden [&_.ant-tabs-nav]:mb-4 [&_.ant-tabs-nav]:shrink-0 [&_.ant-tabs-tab]:px-0 [&_.ant-tabs-tab+.ant-tabs-tab]:ml-[22px] [&_.ant-tabs-content-holder]:!min-h-0 [&_.ant-tabs-content-holder]:!flex-1 [&_.ant-tabs-content-holder]:!overflow-hidden [&_.ant-tabs-content]:!h-full [&_.ant-tabs-tabpane-active]:!h-full [&_.ant-tabs-tabpane-active]:!min-h-0 [&_.ant-tabs-tabpane-active]:!overflow-hidden"
            items={[
              {
                key: 'basic',
                label: t('system.user.form.tabBasic'),
                children: <div className="h-full min-h-0 overflow-auto">{basicFields}</div>,
              },
              {
                key: 'orgs',
                label: t('system.user.form.tabOrganizations'),
                children: (
                  visible && (type !== 'edit' || !loading) ? (
                    <div className="flex h-full min-h-0 flex-col overflow-hidden">
                    {isSyncedUser ? (
                      <p data-testid="synced-user-org-access-warning" className={USER_FORM_NOTICE}>
                        <ExclamationCircleOutlined aria-hidden className={USER_FORM_NOTICE_ICON} />
                        <span>{t('system.user.form.appendedOrgAccessWarning')}</span>
                      </p>
                    ) : null}
                    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                    <RoleTransfer
                      mode="group"
                      enableSubGroupSelect={true}
                      fillHeight
                      searchInHeader
                      defaultExpandAll
                      treeData={selectableGroupTreeData}
                      selectedKeys={selectedGroups}
                      onChange={handleOrganizationChange}
                      disabled={isGroupSelectionLocked}
                      titles={[
                        null,
                        <div key="joined-orgs" className="flex w-full items-center justify-end gap-3">
                          <span>{t('system.user.form.joinedOrganizations')} {selectedOrgNodes.length}</span>
                          <Button
                            type="link"
                            className="h-auto p-0 text-[13px]"
                            disabled={isGroupSelectionLocked || selectedOrgNodes.length === 0}
                            onMouseDown={(event) => event.stopPropagation()}
                            onClick={() => void handleGroupChange([])}
                          >
                            {t('common.clear')}
                          </Button>
                        </div>,
                      ]}
                        targetContent={(
                          <div
                            data-testid="user-joined-orgs"
                            className="flex h-full min-h-0 flex-1 flex-col overflow-y-auto"
                          >
                            {selectedOrgNodes.length === 0 ? (
                              <div className="flex min-h-0 flex-1 items-center justify-center">
                                <CompactEmptyState description={t('system.user.form.noJoinedOrganizations')} />
                              </div>
                            ) : (
                              <div className="flex flex-col gap-2 px-3 py-3">
                                {selectedOrgNodes.map((org) => {
                                  const path = groupPath(filteredTreeData, org.key) || org.title;
                                  const orgKind = orgKindOf(org.syncSource, org.isVirtual);
                                  const chipLabel = orgKind === 'synced'
                                    ? t('system.user.detail.syncedGroup')
                                    : orgKind === 'virtual'
                                      ? t('system.user.detail.virtualGroup')
                                      : t('system.user.detail.normalGroup');
                                  return (
                                    <div key={String(org.key)} className="flex min-h-8 min-w-0 items-center gap-2 rounded-md bg-[var(--color-fill-1)] px-2.5 py-1.5">
                                      <div className="flex min-w-0 flex-1 items-center gap-1.5">
                                        <span title={path} className="min-w-0 truncate text-sm leading-5 text-[var(--color-text-1)]">
                                          {path}
                                        </span>
                                        <span className={orgKindChipClass(orgKind)}>
                                          {chipLabel}
                                        </span>
                                      </div>
                                      <button
                                        type="button"
                                        className="shrink-0 cursor-pointer border-0 bg-transparent p-0 text-[13px] leading-5 text-[color-mix(in_srgb,var(--color-primary)_78%,white)] hover:text-[var(--color-primary)]"
                                        onClick={() => {
                                          setFocusOrgId(String(org.key));
                                          setActiveTab('instance');
                                        }}
                                      >
                                        {t('system.user.form.assignInstancePermissions')} →
                                      </button>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        )}
                    />
                    </div>
                    </div>
                  ) : null
                ),
              },
              {
                key: 'roles',
                label: t('system.user.form.tabRolePermissions'),
                children: activeTab === 'roles' ? (
                  <div className="h-full min-h-0 overflow-auto">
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
                  </div>
                ) : null,
              },
              {
                key: 'instance',
                label: t('system.user.form.tabInstancePermissions'),
                children: activeTab === 'instance' ? (
                  <div className="h-full min-h-0 overflow-auto">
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
                  </div>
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
