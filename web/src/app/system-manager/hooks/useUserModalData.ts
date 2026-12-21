'use client';

import { useState, useCallback, useRef } from 'react';
import { useUserInfoContext } from '@/context/userInfo';
import { canAssignModuleRoles, canAssignPlatformIdentities, extractModuleRoleIds } from '@/app/system-manager/utils/moduleRoles';
import type { FormInstance } from 'antd';
import { message } from 'antd';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { useTranslation } from '@/utils/i18n';
import { useUserApi } from '@/app/system-manager/api/user/index';
import { useGroupApi } from '@/app/system-manager/api/group/index';
import { useClientData } from '@/context/client';
import {
  type TreeSelectNode,
  type UserDetailResponse,
  processRoleTreeData,
  clientsForRoleTree,
  extractGroupIds,
  extractPersonalRoleIds,
  buildFormValuesFromUserDetail,
  buildUserPayload,
  hasNormalGroupSelection,
  mergeRoles,
} from '@/app/system-manager/utils/userFormUtils';
import {
  applyOrgSelections,
  fromDetail,
  removeApp,
  replaceApp,
  type RuleAssignments,
} from '@/app/system-manager/utils/ruleAssignments';
import { useSensitiveFieldEditBehavior as useCESensitiveFieldEditBehavior } from '@/app/system-manager/hooks/useSensitiveFieldEditBehavior';

const loadSensitiveHook = () => {
  try {
    // EE 增强判断：优先加载 enterprise hook，缺失时回退到 CE 默认实现。
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require('@/app/system-manager/(enterprise)/hooks/useSensitiveFieldEditBehavior');
    return mod.useSensitiveFieldEditBehavior || useCESensitiveFieldEditBehavior;
  } catch {
    return useCESensitiveFieldEditBehavior;
  }
};
const useSensitiveFieldEditBehavior = loadSensitiveHook();

interface ModalConfig {
  type: 'add' | 'edit';
  userId?: string;
  groupKeys?: React.Key[];
  groupTreeData?: TreeSelectNode[];
}

export type UserKind = 'normal' | 'superuser' | 'auditor';

interface UseUserModalDataReturn {
  formRef: React.RefObject<FormInstance | null>;
  visible: boolean;
  loading: boolean;
  roleLoading: boolean;
  isSubmitting: boolean;
  type: 'add' | 'edit';
  roleTreeData: TreeDataNode[];
  selectedGroups: React.Key[];
  selectedRoles: number[];
  personalRoleIds: number[];
  ruleAssignments: RuleAssignments;
  organizationRoleIds: number[];
  organizationRoleSourceMap: Record<string, string>;
  userKind: UserKind;
  isSuperuser: boolean;
  isAuditor: boolean;
  isSyncedUser: boolean;
  currentUserId: string;
  setSelectedGroups: (groups: React.Key[]) => void;
  setSelectedRoles: (roles: number[]) => void;
  handleRoleChange: (newRoleIds: React.Key[]) => void;
  handleUserKindChange: (value: UserKind) => void;
  showModal: (config: ModalConfig) => void;
  handleCancel: () => void;
  handleConfirm: (onSuccess: () => void, options?: { onMissingRole?: () => void }) => Promise<void>;
  handleGroupChange: (newGroupIds: React.Key[]) => Promise<void>;
  handleReplaceApp: (orgId: string, app: string, ruleId: number) => void;
  handleRemoveApp: (orgId: string, app: string) => void;
  handleApplyOrgRules: (orgId: string, selections: Record<string, number>) => void;
  refreshRoleTree: () => Promise<void>;
  ensureRoleTabData: () => Promise<void>;
  canEditPlatformIdentities: boolean;
  sensitiveBehavior: ReturnType<typeof useSensitiveFieldEditBehavior>;
}

export function useUserModalData(): UseUserModalDataReturn {
  const { t } = useTranslation();
  const formRef = useRef<FormInstance>(null);
  const { clientData } = useClientData();

  const [currentUserId, setCurrentUserId] = useState('');
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(false);
  const [roleLoading, setRoleLoading] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [type, setType] = useState<'add' | 'edit'>('add');
  const [roleTreeData, setRoleTreeData] = useState<TreeDataNode[]>([]);
  const [selectedGroups, setSelectedGroups] = useState<React.Key[]>([]);
  const [selectedRoles, setSelectedRoles] = useState<number[]>([]);
  const [personalRoleIds, setPersonalRoleIds] = useState<number[]>([]);
  const [ruleAssignments, setRuleAssignments] = useState<RuleAssignments>({});
  const [organizationRoleIds, setOrganizationRoleIds] = useState<number[]>([]);
  const [organizationRoleSourceMap, setOrganizationRoleSourceMap] = useState<Record<string, string>>({});
  const [userKind, setUserKind] = useState<UserKind>('normal');
  const [isSyncedUser, setIsSyncedUser] = useState(false);
  const [groupTreeData, setGroupTreeData] = useState<TreeSelectNode[]>([]);
  // 普通→特权身份切换时缓存个人角色；切回普通时恢复，避免来回切换清空
  const cachedPersonalRoleIds = useRef<number[]>([]);
  const isSuperuser = userKind === 'superuser';
  const isAuditor = userKind === 'auditor';
  const privileged = isSuperuser || isAuditor;

  const { addUser, editUser, getUserDetail, getRoleList } = useUserApi();
  const { isSuperUser: currentUserIsSuperUser, loading: userInfoLoading } = useUserInfoContext();
  const canEditModuleRoles = canAssignModuleRoles(currentUserIsSuperUser);
  const canEditPlatformIdentities = canAssignPlatformIdentities(currentUserIsSuperUser, !userInfoLoading);
  const allModuleRoleIdsRef = useRef<Set<number>>(new Set());
  const initialPersonalRoleIdsRef = useRef<number[]>([]);
  const roleTreeLoadedRef = useRef(false);
  const orgRolesGroupKeyRef = useRef('');
  const selectedGroupsRef = useRef<React.Key[]>([]);
  const personalRoleIdsRef = useRef<number[]>([]);
  const organizationRoleIdsRef = useRef<number[]>([]);
  selectedGroupsRef.current = selectedGroups;
  personalRoleIdsRef.current = personalRoleIds;
  organizationRoleIdsRef.current = organizationRoleIds;
  const { batchGetGroupDetailWithRoles } = useGroupApi();

  const sensitiveBehavior = useSensitiveFieldEditBehavior(formRef);
  const { initField, isAnyFieldEditing, cleanPayload } = sensitiveBehavior;

  const fetchRoleInfoWithOrgRoles = useCallback(
    async () => {
      try {
        setRoleLoading(true);
        const roleData = await getRoleList({ client_list: clientsForRoleTree(clientData) });
        allModuleRoleIdsRef.current = new Set(extractModuleRoleIds(roleData));
        const processedRoleData = processRoleTreeData(roleData, t('common.externalApp'), canEditModuleRoles);
        setRoleTreeData(processedRoleData);
      } catch {
        message.error(t('common.fetchFailed'));
      } finally {
        setRoleLoading(false);
      }
    },
    [getRoleList, clientData, t, canEditModuleRoles]
  );

  const fetchOrganizationRoleIds = useCallback(
    async (groupIds: React.Key[]): Promise<number[]> => {
      if (groupIds.length === 0) {
        organizationRoleIdsRef.current = [];
        setOrganizationRoleIds([]);
        setOrganizationRoleSourceMap({});
        return [];
      }

      try {
        const groupDetails = await batchGetGroupDetailWithRoles({
          group_ids: groupIds.map((id) => String(id)),
        });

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

        const orgRoleIds = [...new Set(
          groupDetails.flatMap((detail) => [
            ...(detail.own_role_ids || []),
            ...(detail.inherited_role_ids || []),
          ])
        )];

        organizationRoleIdsRef.current = orgRoleIds;
        setOrganizationRoleIds(orgRoleIds);
        setOrganizationRoleSourceMap(orgRoleSourceMap);
        return orgRoleIds;
      } catch (error) {
        console.error('Failed to fetch group roles:', error);
        organizationRoleIdsRef.current = [];
        setOrganizationRoleIds([]);
        setOrganizationRoleSourceMap({});
        return [];
      }
    },
    [batchGetGroupDetailWithRoles]
  );

  const loadOrgRolesIfNeeded = useCallback(async (): Promise<number[]> => {
    const groups = selectedGroupsRef.current;
    const groupsKey = groups.map(String).slice().sort().join('\0');
    if (orgRolesGroupKeyRef.current === groupsKey) {
      return organizationRoleIdsRef.current;
    }
    const orgIds = await fetchOrganizationRoleIds(groups);
    orgRolesGroupKeyRef.current = groupsKey;
    organizationRoleIdsRef.current = orgIds;
    const merged = mergeRoles(personalRoleIdsRef.current, orgIds);
    setSelectedRoles(merged);
    formRef.current?.setFieldsValue({ roles: merged });
    return orgIds;
  }, [fetchOrganizationRoleIds]);

  const ensureRoleTabData = useCallback(async () => {
    const needTree = !roleTreeLoadedRef.current;
    const groupsKey = selectedGroupsRef.current.map(String).slice().sort().join('\0');
    const needOrgRoles = orgRolesGroupKeyRef.current !== groupsKey;
    if (!needTree && !needOrgRoles) {
      return;
    }
    const tasks: Promise<unknown>[] = [];
    if (needTree) {
      tasks.push(fetchRoleInfoWithOrgRoles().then(() => {
        roleTreeLoadedRef.current = true;
      }));
    }
    if (needOrgRoles) {
      tasks.push(loadOrgRolesIfNeeded());
    }
    await Promise.all(tasks);
  }, [fetchRoleInfoWithOrgRoles, loadOrgRolesIfNeeded]);

  const fetchUserDetail = useCallback(
    async (userId: string) => {
      setLoading(true);
      try {
        const id = clientData.map((client) => client.id);
        const userDetail: UserDetailResponse = await getUserDetail({ user_id: userId, id });
        if (userDetail) {
          setCurrentUserId(userId);
          const userGroupIds = extractGroupIds(userDetail);
          setSelectedGroups(userGroupIds);

          const personalRoles = extractPersonalRoleIds(userDetail);
          initialPersonalRoleIdsRef.current = personalRoles;
          const allRoles = mergeRoles(personalRoles, []);

          setPersonalRoleIds(personalRoles);
          setSelectedRoles(allRoles);
          setUserKind(userDetail?.is_superuser ? 'superuser' : userDetail?.is_auditor ? 'auditor' : 'normal');
          setIsSyncedUser(userDetail.sync_source != null);

          const formValues = buildFormValuesFromUserDetail(userDetail, allRoles, userGroupIds);
          formRef.current?.setFieldsValue(formValues);
          setRuleAssignments(fromDetail(userDetail.groups ?? []));

          // EE 增强判断：将 email / phone 初始化为敏感字段状态，供 enterprise hook 决定 plain / overwrite 行为。
          initField('email', formValues.email);
          initField('phone', formValues.phone);
        }
      } catch {
        message.error(t('common.fetchFailed'));
      } finally {
        setLoading(false);
      }
    },
    [clientData, getUserDetail, initField, t]
  );

  const showModal = useCallback(
    ({ type: modalType, userId, groupKeys = [], groupTreeData: nextGroupTreeData = [] }: ModalConfig) => {
      setVisible(true);
      setType(modalType);
      setGroupTreeData(nextGroupTreeData);
      formRef.current?.resetFields();
      setUserKind('normal');
      setIsSyncedUser(false);
      initialPersonalRoleIdsRef.current = [];
      roleTreeLoadedRef.current = false;
      orgRolesGroupKeyRef.current = '';
      setRoleTreeData([]);
      setOrganizationRoleIds([]);
      setOrganizationRoleSourceMap({});

      if (modalType === 'edit' && userId) {
        fetchUserDetail(userId);
      } else if (modalType === 'add') {
        setSelectedGroups(groupKeys);
        setPersonalRoleIds([]);
        setSelectedRoles([]);
        setRuleAssignments({});

        setTimeout(() => {
          formRef.current?.setFieldsValue({
            groups: groupKeys,
            zoneinfo: 'Asia/Shanghai',
            locale: 'zh-Hans',
            is_superuser: false,
            user_kind: 'normal',
          });
        }, 0);
      }
    },
    [fetchUserDetail]
  );

  const handleCancel = useCallback(() => {
    setVisible(false);
  }, []);

  const handleConfirm = useCallback(
    async (onSuccess: () => void, options?: { onMissingRole?: () => void }) => {
      try {
        if (isAnyFieldEditing()) {
          message.error(t('system.user.form.pendingSensitiveEdit'));
          return;
        }

        setIsSubmitting(true);
        const formData = await formRef.current?.validateFields();

        if (!privileged && selectedGroups.length === 0) {
          message.error(t('system.user.form.groupSelectionRequired'));
          return;
        }

        if (!privileged && !hasNormalGroupSelection(selectedGroups, groupTreeData)) {
          message.error(t('system.user.form.normalGroupRequired'));
          return;
        }

        if (type === 'edit' && !privileged) {
          const orgIds = personalRoleIdsRef.current.length > 0
            ? organizationRoleIdsRef.current
            : await loadOrgRolesIfNeeded();
          if (mergeRoles(personalRoleIdsRef.current, orgIds).length === 0) {
            options?.onMissingRole?.();
            message.error(t('system.user.form.roleSelectionRequired'));
            return;
          }
        }

        let payload = buildUserPayload(
          {
            ...formData,
            groups: selectedGroups,
            roles: selectedRoles,
            is_superuser: isSuperuser,
            is_auditor: isAuditor,
          },
          canEditModuleRoles
            ? personalRoleIds
            : Array.from(new Set([
              ...personalRoleIds.filter((id) => !allModuleRoleIdsRef.current.has(id)),
              ...initialPersonalRoleIdsRef.current.filter((id) => allModuleRoleIdsRef.current.has(id)),
            ])),
          ruleAssignments,
          isSuperuser,
          isAuditor
        );

        if (type === 'edit') {
          // EE 增强判断：编辑态对敏感字段做 payload 裁剪，避免 overwrite 模式下未确认的新值误覆盖原值。
          payload = cleanPayload(payload, ['email', 'phone']);
        }

        if (type === 'add') {
          // addUser 成功时若返回 data.email_sent / data.email_error,表示初始密码通知链路有附加状态。
          // 注意:request 工具已解包 result 字段,addResult 直接是 data 子对象。
          const addResult: any = await addUser(payload);
          if (addResult?.email_sent === true) {
            message.success(`${t('common.addSuccess')}\n${t('system.user.form.initialPasswordEmailSent')}`, 6);
          } else if (addResult?.email_sent === false) {
            message.warning(
              `${t('common.addSuccess')}\n${t('system.user.form.initialPasswordEmailFailed')}：${addResult.email_error || t('common.saveFailed')}`,
              8
            );
          } else {
            message.success(t('common.addSuccess'));
          }
        } else {
          await editUser({ user_id: currentUserId, ...payload });
          message.success(t('common.updateSuccess'));
        }
        onSuccess();
        setVisible(false);
      } catch (error: unknown) {
        const err = error as { errorFields?: Array<{ errors: string[] }> };
        if (err.errorFields && err.errorFields.length) {
          const firstFieldErrorMessage = err.errorFields[0].errors[0];
          message.error(firstFieldErrorMessage || t('common.valFailed'));
        } else {
          message.error(t('common.saveFailed'));
        }
      } finally {
        setIsSubmitting(false);
      }
    },
    [
      addUser,
      cleanPayload,
      canEditModuleRoles,
      currentUserId,
      editUser,
      ruleAssignments,
      isAnyFieldEditing,
      isAuditor,
      isSuperuser,
      loadOrgRolesIfNeeded,
      privileged,
      personalRoleIds,
      selectedGroups,
      selectedRoles,
      t,
      type,
    ]
  );

  const handleRoleChange = useCallback(
    (newRoleIds: React.Key[]) => {
      const nextPersonalRoleIds = newRoleIds.map((roleId) => Number(roleId));
      setPersonalRoleIds(nextPersonalRoleIds);

      const mergedRoleIds = mergeRoles(nextPersonalRoleIds, organizationRoleIds);
      setSelectedRoles(mergedRoleIds);
      formRef.current?.setFieldsValue({ roles: mergedRoleIds });
    },
    [organizationRoleIds]
  );

  const handleUserKindChange = useCallback(
    (value: UserKind) => {
      if (!canEditPlatformIdentities) {
        return;
      }
      const nextPrivileged = value === 'superuser' || value === 'auditor';
      const wasPrivileged = userKind === 'superuser' || userKind === 'auditor';
      setUserKind(value);

      let nextSelectedRoles: number[];
      if (nextPrivileged) {
        if (!wasPrivileged) {
          cachedPersonalRoleIds.current = personalRoleIds;
        }
        setPersonalRoleIds([]);
        nextSelectedRoles = [];
      } else {
        const restoredPersonalRoleIds = cachedPersonalRoleIds.current;
        setPersonalRoleIds(restoredPersonalRoleIds);
        nextSelectedRoles = mergeRoles(restoredPersonalRoleIds, organizationRoleIds);
      }

      setSelectedRoles(nextSelectedRoles);

      formRef.current?.setFieldsValue({
        user_kind: value,
        is_superuser: value === 'superuser',
        roles: nextSelectedRoles,
      });
    },
    [canEditPlatformIdentities, personalRoleIds, organizationRoleIds, userKind]
  );

  const handleGroupChange = useCallback(
    async (newGroupIds: React.Key[]) => {
      setSelectedGroups(newGroupIds);
      formRef.current?.setFieldsValue({ groups: newGroupIds });

      const newOrgRoleIds = await fetchOrganizationRoleIds(newGroupIds);

      const updatedRoles = mergeRoles(personalRoleIds, newOrgRoleIds);

      setSelectedRoles(updatedRoles);
      formRef.current?.setFieldsValue({ roles: updatedRoles });
    },
    [fetchOrganizationRoleIds, personalRoleIds]
  );

  const handleReplaceApp = useCallback((orgId: string, app: string, ruleId: number) => {
    setRuleAssignments((current) => replaceApp(current, orgId, app, ruleId));
  }, []);

  const handleRemoveApp = useCallback((orgId: string, app: string) => {
    setRuleAssignments((current) => removeApp(current, orgId, app));
  }, []);

  const handleApplyOrgRules = useCallback((orgId: string, selections: Record<string, number>) => {
    setRuleAssignments((current) => applyOrgSelections(current, orgId, selections));
  }, []);

  return {
    formRef,
    visible,
    loading,
    roleLoading,
    isSubmitting,
    type,
    roleTreeData,
    selectedGroups,
    selectedRoles,
    personalRoleIds,
    ruleAssignments,
    organizationRoleIds,
    organizationRoleSourceMap,
    userKind,
    isSuperuser,
    isAuditor,
    isSyncedUser,
    currentUserId,
    setSelectedGroups,
    setSelectedRoles,
    handleRoleChange,
    handleUserKindChange,
    showModal,
    handleCancel,
    handleConfirm,
    handleGroupChange,
    handleReplaceApp,
    handleRemoveApp,
    handleApplyOrgRules,
    refreshRoleTree: fetchRoleInfoWithOrgRoles,
    ensureRoleTabData,
    canEditPlatformIdentities,
    sensitiveBehavior,
  };
}
