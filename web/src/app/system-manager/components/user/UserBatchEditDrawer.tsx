'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Drawer, Modal, Tabs, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { useTranslation } from '@/utils/i18n';
import usePermissions from '@/hooks/usePermissions';
import { useClientData } from '@/context/client';
import { useUserInfoContext } from '@/context/userInfo';
import RoleTransfer from '@/app/system-manager/components/user/roleTransfer';
import UserRolePermissionTab from '@/app/system-manager/components/user/userRolePermissionTab';
import UserInstancePermissionTab from '@/app/system-manager/components/user/userInstancePermissionTab';
import CompactEmptyState from '@/components/compact-empty-state';
import CustomTable from '@/components/custom-table';
import { USER_EDIT_DRAWER_WIDTH, USER_FORM_NOTICE } from '@/app/system-manager/components/user/userDrawerVisual';
import { useUserApi } from '@/app/system-manager/api/user/index';
import { useGroupApi } from '@/app/system-manager/api/group/index';
import { canAssignModuleRoles } from '@/app/system-manager/utils/moduleRoles';
import {
  clientsForRoleTree,
  disableSyncedGroupSelection,
  filterSyncedGroupsForLocalUser,
  flattenTreeSelectNodes,
  processRoleTreeData,
  transformTreeDataForSelect,
} from '@/app/system-manager/utils/userFormUtils';
import {
  applyOrgSelections,
  flatten,
  removeApp,
  replaceApp,
  type RuleAssignments,
} from '@/app/system-manager/utils/ruleAssignments';
import { previewSelectedUsers, type SelectedUserPreview } from '@/app/system-manager/utils/userBatchSelection';
import type { BatchUpdateUsersFailedItem, BatchUpdateUsersResponse, UserDataType } from '@/app/system-manager/types/user';
import type { TreeSelectNode } from '@/app/system-manager/utils/userFormUtils';

const FAILED_REASON_I18N: Record<string, string> = {
  no_permission: 'system.user.batchEdit.failedReasons.noPermission',
  cannot_join_org: 'system.user.batchEdit.failedReasons.cannotJoinOrg',
  grant_scope_insufficient: 'system.user.batchEdit.failedReasons.grantScopeInsufficient',
  user_not_found: 'system.user.batchEdit.failedReasons.userNotFound',
  write_failed: 'system.user.batchEdit.failedReasons.writeFailed',
};

function translateFailedReason(
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
  reason: string,
) {
  return t(FAILED_REASON_I18N[reason] || 'system.user.batchEdit.failedReasons.unknown');
}

function failedUsername(item: BatchUpdateUsersFailedItem, selectedUsers: UserDataType[]) {
  if (item.username) {
    return item.username;
  }
  const local = selectedUsers.find((user) => String(user.key) === String(item.id) || String(user.id) === String(item.id));
  return local?.username || String(item.id);
}

function formatFailedItem(
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
  item: BatchUpdateUsersFailedItem,
  selectedUsers: UserDataType[],
) {
  return t('system.user.batchEdit.failedItem', undefined, {
    username: failedUsername(item, selectedUsers),
    id: String(item.id),
    reason: translateFailedReason(t, item.reason),
  });
}

const DATA_RULE_PERMISSION_PATH = '/system-manager/application/manage/data';

interface UserBatchEditDrawerProps {
  open: boolean;
  userIds: React.Key[];
  selectedUsers: UserDataType[];
  treeData: TreeDataNode[];
  onClose: () => void;
  onSuccess: () => void;
  onRemoveUser: (userId: React.Key) => void;
}

const UserBatchEditDrawer: React.FC<UserBatchEditDrawerProps> = ({
  open,
  userIds,
  selectedUsers,
  treeData,
  onClose,
  onSuccess,
  onRemoveUser,
}) => {
  const { t } = useTranslation();
  const { clientData } = useClientData();
  const { isSuperUser } = useUserInfoContext();
  const { hasPermission: hasDataRulePermission } = usePermissions(DATA_RULE_PERMISSION_PATH);
  const { getRoleList, batchUpdateUsers } = useUserApi();
  const { batchGetGroupDetailWithRoles } = useGroupApi();
  const getRoleListRef = useRef(getRoleList);
  const batchUpdateUsersRef = useRef(batchUpdateUsers);
  const batchGetGroupDetailWithRolesRef = useRef(batchGetGroupDetailWithRoles);
  getRoleListRef.current = getRoleList;
  batchUpdateUsersRef.current = batchUpdateUsers;
  batchGetGroupDetailWithRolesRef.current = batchGetGroupDetailWithRoles;

  const [activeTab, setActiveTab] = useState('orgs');
  const [selectedGroups, setSelectedGroups] = useState<React.Key[]>([]);
  const [personalRoleIds, setPersonalRoleIds] = useState<number[]>([]);
  const [organizationRoleIds, setOrganizationRoleIds] = useState<number[]>([]);
  const [organizationRoleSourceMap, setOrganizationRoleSourceMap] = useState<Record<string, string>>({});
  const [ruleAssignments, setRuleAssignments] = useState<RuleAssignments>({});
  const [roleTreeData, setRoleTreeData] = useState<TreeDataNode[]>([]);
  const [roleLoading, setRoleLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [conflictResult, setConflictResult] = useState<BatchUpdateUsersResponse | null>(null);
  const [selectedUsersOpen, setSelectedUsersOpen] = useState(false);

  const canViewRules = hasDataRulePermission(['View']);
  const canAddRules = hasDataRulePermission(['Add']);
  const canEditRules = hasDataRulePermission(['Edit']);
  const canEditModuleRoles = canAssignModuleRoles(isSuperUser);
  const hasLocalUser = selectedUsers.some((user) => user.sync_source == null) || selectedUsers.length !== userIds.length;

  const filteredTreeData = useMemo(
    () => (treeData ? transformTreeDataForSelect(treeData) : []),
    [treeData],
  );
  const selectableGroupTreeData = useMemo(() => {
    const visibleGroups = filterSyncedGroupsForLocalUser(filteredTreeData);
    return hasLocalUser ? visibleGroups : disableSyncedGroupSelection(visibleGroups);
  }, [filteredTreeData, hasLocalUser]);
  const selectedOrgNodes = useMemo(() => {
    const groupMap = new Map(flattenTreeSelectNodes(filteredTreeData).map((node) => [String(node.key), node]));
    return selectedGroups.map((id) => groupMap.get(String(id))).filter(Boolean) as TreeSelectNode[];
  }, [filteredTreeData, selectedGroups]);
  const selectedUserPreview = useMemo(
    () => previewSelectedUsers(userIds, selectedUsers),
    [selectedUsers, userIds],
  );
  const selectedUserColumns = useMemo<ColumnsType<SelectedUserPreview>>(
    () => [
      {
        title: t('system.user.table.username'),
        dataIndex: 'username',
      },
      {
        title: t('system.user.table.lastName'),
        dataIndex: 'displayName',
      },
      {
        title: t('system.permission.actions'),
        key: 'action',
        width: 80,
        render: (_: unknown, user: SelectedUserPreview) => (
          <Button
            type="link"
            danger
            className="h-auto p-0 text-[13px]"
            onClick={() => onRemoveUser(user.key)}
          >
            {t('system.user.batchEdit.removeUser')}
          </Button>
        ),
      },
    ],
    [onRemoveUser, t],
  );

  useEffect(() => {
    if (!open) {
      setSelectedUsersOpen(false);
      return;
    }
    setActiveTab('orgs');
    setSelectedGroups([]);
    setPersonalRoleIds([]);
    setOrganizationRoleIds([]);
    setOrganizationRoleSourceMap({});
    setRuleAssignments({});
    setConflictResult(null);
    setSelectedUsersOpen(false);
  }, [open]);

  useEffect(() => {
    if (!open || activeTab !== 'roles') {
      return;
    }
    let cancelled = false;
    setRoleLoading(true);
    getRoleListRef.current({ client_list: clientsForRoleTree(clientData) })
      .then((roleData) => {
        if (!cancelled) {
          setRoleTreeData(processRoleTreeData(roleData, t('common.externalApp'), canEditModuleRoles));
        }
      })
      .catch(() => {
        if (!cancelled) {
          message.error(t('common.fetchFailed'));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setRoleLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activeTab, canEditModuleRoles, clientData, open, t]);

  useEffect(() => {
    if (!open) {
      return;
    }
    if (selectedGroups.length === 0) {
      setOrganizationRoleIds([]);
      setOrganizationRoleSourceMap({});
      return;
    }
    let cancelled = false;
    batchGetGroupDetailWithRolesRef.current({ group_ids: selectedGroups.map((id) => String(id)) })
      .then((groupDetails) => {
        if (cancelled) {
          return;
        }
        const orgRoleSourceMap = groupDetails.reduce<Record<string, string>>((acc, detail) => {
          [...(detail.own_role_ids || []), ...(detail.inherited_role_ids || [])].forEach((roleId) => {
            const roleKey = String(roleId);
            const existingGroupNames = acc[roleKey] ? acc[roleKey].split(', ') : [];
            if (!existingGroupNames.includes(detail.group_name)) {
              acc[roleKey] = [...existingGroupNames, detail.group_name].filter(Boolean).join(', ');
            }
          });
          return acc;
        }, {});
        setOrganizationRoleIds([...new Set(groupDetails.flatMap((detail) => [
          ...(detail.own_role_ids || []),
          ...(detail.inherited_role_ids || []),
        ]))]);
        setOrganizationRoleSourceMap(orgRoleSourceMap);
      })
      .catch(() => {
        if (!cancelled) {
          setOrganizationRoleIds([]);
          setOrganizationRoleSourceMap({});
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, selectedGroups]);

  const submitBatch = async (overwriteConflicts: boolean) => {
    const ruleIds = flatten(ruleAssignments);
    if (selectedGroups.length === 0 && personalRoleIds.length === 0 && ruleIds.length === 0) {
      message.error(t('system.user.batchEdit.emptyChanges'));
      return;
    }
    setSubmitting(true);
    try {
      const response = await batchUpdateUsersRef.current({
        user_ids: userIds,
        group_ids: selectedGroups,
        role_ids: personalRoleIds,
        rule_ids: ruleIds,
        overwrite_conflicts: overwriteConflicts,
      });
      if (response.overwrite_required) {
        setConflictResult(response);
        return;
      }
      setConflictResult(null);
      if (response.failed.length === 0) {
        message.success(t('common.updateSuccess'));
        onSuccess();
        onClose();
        return;
      }
      message.error([
        t('system.user.batchEdit.resultSummary', undefined, {
          success: String(response.success_ids.length),
          failed: String(response.failed.length),
          total: String(response.total),
        }),
        ...response.failed.map((item) => formatFailedItem(t, item, selectedUsers)),
      ].join(' '));
    } catch {
      message.error(t('common.operationFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <Drawer
        title={t('system.user.batchEdit.title')}
        width={USER_EDIT_DRAWER_WIDTH}
        open={open}
        onClose={onClose}
        destroyOnHidden
        classNames={{
          wrapper: '!shadow-none',
          content: '!overflow-hidden',
          header: '!px-6 !pt-4 !pb-0 [&_.ant-drawer-title]:text-base [&_.ant-drawer-title]:font-semibold',
          body: '!px-6 !pt-3 !pb-5 flex min-h-0 flex-col !overflow-hidden',
          footer: '!px-6 !py-3 border-t border-[var(--color-border-1)]',
        }}
        footer={(
          <div className="flex justify-end gap-2">
            <Button onClick={onClose}>{t('common.cancel')}</Button>
            <Button type="primary" loading={submitting} onClick={() => void submitBatch(false)}>
              {t('common.confirm')}
            </Button>
          </div>
        )}
      >
        <p className={USER_FORM_NOTICE}>{t('system.user.batchEdit.appendOnlyHint')}</p>
        <div className="mb-3 flex shrink-0 items-center justify-between gap-3" data-testid="batch-edit-selected-users">
          <span className="text-[13px] text-[var(--color-text-1)]">
            {t('system.user.batchEdit.selectedUsers', undefined, { count: String(selectedUserPreview.length) })}
          </span>
          <Button
            type="link"
            className="h-auto px-0"
            data-testid="batch-edit-view-selected-users"
            onClick={() => setSelectedUsersOpen(true)}
          >
            {t('system.user.batchEdit.viewSelectedUsers')}
          </Button>
        </div>
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          className="flex h-full min-h-0 flex-1 flex-col overflow-hidden [&_.ant-tabs-nav]:mb-4 [&_.ant-tabs-nav]:shrink-0 [&_.ant-tabs-content-holder]:!min-h-0 [&_.ant-tabs-content-holder]:!flex-1 [&_.ant-tabs-content-holder]:!overflow-hidden [&_.ant-tabs-content]:!h-full [&_.ant-tabs-tabpane-active]:!h-full"
          items={[
            {
              key: 'orgs',
              label: t('system.user.form.tabOrganizations'),
              children: (
                <div className="flex h-full min-h-0 flex-col overflow-hidden" data-testid="batch-edit-org-tab">
                  <RoleTransfer
                    mode="group"
                    enableSubGroupSelect
                    fillHeight
                    searchInHeader
                    defaultExpandAll
                    treeData={selectableGroupTreeData}
                    selectedKeys={selectedGroups}
                    onChange={setSelectedGroups}
                    titles={[
                      null,
                      <div key="joined-orgs" className="flex w-full items-center justify-end gap-3">
                        <span>{t('system.user.batchEdit.selectedOrganizations')} {selectedOrgNodes.length}</span>
                      </div>,
                    ]}
                    targetContent={(
                      <div className="flex h-full min-h-0 flex-1 flex-col overflow-y-auto">
                        {selectedOrgNodes.length === 0 ? (
                          <div className="flex min-h-0 flex-1 items-center justify-center">
                            <CompactEmptyState description={t('system.user.batchEdit.noSelectedOrganizations')} />
                          </div>
                        ) : (
                          <div className="flex flex-col gap-2 px-3 py-3">
                            {selectedOrgNodes.map((org) => (
                              <div key={String(org.key)} className="rounded-md bg-[var(--color-fill-1)] px-2.5 py-1.5 text-sm text-[var(--color-text-1)]">
                                {org.title}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  />
                </div>
              ),
            },
            {
              key: 'roles',
              label: t('system.user.form.tabRolePermissions'),
              children: activeTab === 'roles' ? (
                <div className="h-full min-h-0 overflow-auto" data-testid="batch-edit-role-tab">
                  <UserRolePermissionTab
                    userKind="normal"
                    canEditPlatformIdentities={false}
                    roleTreeData={roleTreeData}
                    personalRoleIds={personalRoleIds}
                    organizationRoleIds={organizationRoleIds}
                    organizationRoleSourceMap={organizationRoleSourceMap}
                    roleLoading={roleLoading}
                    onUserKindChange={() => undefined}
                    onRoleChange={(roleIds) => setPersonalRoleIds(roleIds.map((id) => Number(id)))}
                    onRefreshRoleTree={async () => undefined}
                  />
                </div>
              ) : null,
            },
            {
              key: 'instance',
              label: t('system.user.form.tabInstancePermissions'),
              children: activeTab === 'instance' ? (
                <div className="h-full min-h-0 overflow-auto" data-testid="batch-edit-instance-tab">
                  <UserInstancePermissionTab
                    selectedGroups={selectedGroups}
                    treeData={filteredTreeData}
                    ruleAssignments={ruleAssignments}
                    canViewRules={canViewRules}
                    canAddRules={canAddRules}
                    canEditRules={canEditRules}
                    onReplaceApp={(orgId, app, ruleId) => setRuleAssignments((current) => replaceApp(current, orgId, app, ruleId))}
                    onRemoveApp={(orgId, app) => setRuleAssignments((current) => removeApp(current, orgId, app))}
                    onApplyOrgRules={(orgId, selections) => setRuleAssignments((current) => applyOrgSelections(current, orgId, selections))}
                  />
                </div>
              ) : null,
            },
          ]}
        />
      </Drawer>
      <Modal
        open={selectedUsersOpen}
        title={t('system.user.batchEdit.selectedUsersTitle')}
        width={640}
        centered
        destroyOnHidden
        onCancel={() => setSelectedUsersOpen(false)}
        footer={(
          <div className="flex justify-end gap-2">
            <Button data-testid="batch-edit-selected-users-cancel" onClick={() => setSelectedUsersOpen(false)}>
              {t('common.cancel')}
            </Button>
            <Button type="primary" onClick={() => setSelectedUsersOpen(false)}>
              {t('common.confirm')}
            </Button>
          </div>
        )}
      >
        <div data-testid="batch-edit-selected-users-dialog">
          <CustomTable
            size="small"
            pagination={false}
            autoScrollX={false}
            tableLayout="fixed"
            rowKey="key"
            scroll={{ y: 320 }}
            dataSource={selectedUserPreview}
            columns={selectedUserColumns}
          />
        </div>
      </Modal>
      <Modal
        open={Boolean(conflictResult)}
        title={t('system.user.batchEdit.conflictTitle')}
        centered
        destroyOnHidden
        onCancel={() => setConflictResult(null)}
        footer={(
          <div className="flex justify-end gap-2">
            <Button data-testid="batch-edit-abort" onClick={() => setConflictResult(null)}>
              {t('system.user.batchEdit.abort')}
            </Button>
            <Button
              type="primary"
              data-testid="batch-edit-overwrite"
              loading={submitting}
              onClick={() => {
                setConflictResult(null);
                void submitBatch(true);
              }}
            >
              {t('system.user.batchEdit.overwrite')}
            </Button>
          </div>
        )}
      >
        {conflictResult ? (
          <div className="flex flex-col gap-2" data-testid="batch-edit-conflict-dialog">
            <p className="mb-0 text-sm text-[var(--color-text-2)]">{t('system.user.batchEdit.conflictContent')}</p>
            <ul className="mb-0 max-h-48 list-disc overflow-auto pl-5 text-sm text-[var(--color-text-1)]">
              {conflictResult.conflicts.map((item) => (
                <li key={`${item.user_id}-${item.group_id}-${item.app}`}>
                  {t('system.user.batchEdit.conflictItem', undefined, {
                    username: item.username,
                    app: item.app,
                    current: item.current_rule_name,
                    next: item.submitted_rule_name,
                  })}
                </li>
              ))}
            </ul>
            {conflictResult.failed.length > 0 ? (
              <>
                <p className="mb-0 text-sm text-[var(--color-text-2)]">{t('system.user.batchEdit.conflictFailedHint')}</p>
                <ul
                  className="mb-0 max-h-48 list-disc overflow-auto pl-5 text-sm text-[var(--color-text-1)]"
                  data-testid="batch-edit-conflict-failed"
                >
                  {conflictResult.failed.map((item) => (
                    <li key={`failed-${item.id}`}>{formatFailedItem(t, item, selectedUsers)}</li>
                  ))}
                </ul>
              </>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </>
  );
};

export default UserBatchEditDrawer;
