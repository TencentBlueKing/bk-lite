import React, { useState, useRef, forwardRef, useImperativeHandle, useEffect } from 'react';
import { Input, Button, Form, message, Checkbox, Tooltip, Drawer } from 'antd';
import { InfoCircleOutlined } from '@ant-design/icons';
import type { FormInstance } from 'antd';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { useTranslation } from '@/utils/i18n';
import { useGroupApi } from '@/app/system-manager/api/group';
import { useUserApi } from '@/app/system-manager/api/user';
import { useClientData } from '@/context/client';
import UserRolePermissionTab from '@/app/system-manager/components/user/userRolePermissionTab';
import { clientsForRoleTree, processRoleTreeData } from '@/app/system-manager/utils/userFormUtils';
import { USER_EDIT_DRAWER_WIDTH, orgKindChipClass, orgKindOf } from '@/app/system-manager/components/user/userDrawerVisual';

interface ModalProps {
  onSuccess: () => void;
  clientDataOverride?: Array<{ name?: string | null }>;
  fetchGroupDetailWithRolesAction?: (params: { group_id: string | number }) => Promise<{
    allow_inherit_roles?: boolean;
    own_role_ids?: number[];
    inherited_role_ids?: number[];
    inherited_role_source_map?: Record<string, string>;
  }>;
  fetchRoleListAction?: (params: {
    client_list?: Array<{ name?: string | null }>;
  }) => Promise<Array<{
    id: number;
    name: string;
    display_name?: string;
    is_build_in?: boolean;
    children: Array<{ id: number; name: string }>;
  }>>;
  updateGroupAction?: (params: {
    group_id: string | number;
    group_name: string;
    role_ids: number[];
    allow_inherit_roles: boolean;
  }) => Promise<unknown>;
}

interface ModalConfig {
  type: 'edit';
  groupId: string | number;
  groupName?: string;
  roleIds?: number[];
  canRename?: boolean;
  /** 上级路径。空字符串表示根组织；不传表示调用方没有这条信息。 */
  parentPath?: string;
  isVirtual?: boolean;
  syncSource?: number | null;
}

export interface GroupModalRef {
  showModal: (config: ModalConfig) => void;
}

const dash = '--';
const fieldLabelClass = 'mb-2 text-sm font-normal leading-[22px] text-[var(--color-text-2)]';
const fieldValueClass = 'truncate text-sm font-normal leading-[22px] text-[var(--color-text-1)]';

const GroupEditModal = forwardRef<GroupModalRef, ModalProps>(({
  onSuccess,
  clientDataOverride,
  fetchGroupDetailWithRolesAction,
  fetchRoleListAction,
  updateGroupAction,
}, ref) => {
  const { t } = useTranslation();
  const { clientData } = useClientData();
  const formRef = useRef<FormInstance>(null);
  const [visible, setVisible] = useState(false);
  const [roleLoading, setRoleLoading] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [currentGroupId, setCurrentGroupId] = useState<string | number>('');
  const [currentGroupName, setCurrentGroupName] = useState<string>('');
  const [roleTreeData, setRoleTreeData] = useState<TreeDataNode[]>([]);
  const [selectedRoleIds, setSelectedRoleIds] = useState<number[]>([]);
  const [inheritedRoleIds, setInheritedRoleIds] = useState<number[]>([]);
  const [inheritedRoleSourceMap, setInheritedRoleSourceMap] = useState<Record<string, string>>({});
  const [allowInheritRoles, setAllowInheritRoles] = useState(false);
  const [canRename, setCanRename] = useState(true);
  const [parentPath, setParentPath] = useState<string | undefined>(undefined);
  const [isVirtual, setIsVirtual] = useState(false);
  const [syncSource, setSyncSource] = useState<number | null>(null);

  const { updateGroup, getGroupDetailWithRoles } = useGroupApi();
  const { getRoleList } = useUserApi();
  const resolvedClientData = clientDataOverride ?? clientData;
  const loadGroupDetailWithRoles = fetchGroupDetailWithRolesAction ?? getGroupDetailWithRoles;
  const loadRoleList = fetchRoleListAction ?? getRoleList;
  const submitGroupUpdate = updateGroupAction ?? updateGroup;

  useEffect(() => {
    if (visible && formRef.current) {
      setTimeout(() => {
        formRef.current?.setFieldsValue({
          groupName: currentGroupName,
          allowInheritRoles,
        });
      }, 0);
    }
  }, [visible, currentGroupName, allowInheritRoles]);

  const fetchAvailableRoles = async () => {
    try {
      setRoleLoading(true);
      const roleData = await loadRoleList({ client_list: clientsForRoleTree(resolvedClientData) });
      setRoleTreeData(processRoleTreeData(roleData, t('common.externalApp'), false));
    } catch (error) {
      console.error('Failed to fetch roles:', error);
      message.error(t('common.fetchFailed'));
    } finally {
      setRoleLoading(false);
    }
  };

  const fetchGroupDetail = async (groupId: string | number) => {
    try {
      const detail = await loadGroupDetailWithRoles({ group_id: groupId });
      setInheritedRoleIds(detail.inherited_role_ids || []);
      setInheritedRoleSourceMap(detail.inherited_role_source_map || {});
      setSelectedRoleIds(detail.own_role_ids || []);
      setAllowInheritRoles(detail.allow_inherit_roles ?? false);
      formRef.current?.setFieldsValue({
        allowInheritRoles: detail.allow_inherit_roles ?? false,
      });
    } catch (error) {
      console.error('Failed to fetch group detail:', error);
    }
  };

  useImperativeHandle(ref, () => ({
    showModal: ({
      type,
      groupId,
      groupName,
      canRename: nextCanRename = true,
      parentPath: nextParentPath,
      isVirtual: nextIsVirtual = false,
      syncSource: nextSyncSource = null,
    }) => {
      setVisible(true);
      setCurrentGroupId(groupId);
      setCurrentGroupName(groupName || '');
      setAllowInheritRoles(false);
      setCanRename(nextCanRename);
      setParentPath(nextParentPath);
      setIsVirtual(nextIsVirtual);
      setSyncSource(nextSyncSource ?? null);
      setSelectedRoleIds([]);
      setInheritedRoleIds([]);
      setInheritedRoleSourceMap({});
      formRef.current?.resetFields();

      if (type === 'edit') {
        fetchGroupDetail(groupId);
        fetchAvailableRoles();
      }
    },
  }));

  const resetRoleState = () => {
    setSelectedRoleIds([]);
    setInheritedRoleIds([]);
    setInheritedRoleSourceMap({});
  };

  const handleCancel = () => {
    setVisible(false);
    resetRoleState();
  };

  const handleConfirm = async () => {
    try {
      setIsSubmitting(true);
      const formData = await formRef.current?.validateFields();

      await submitGroupUpdate({
        group_id: currentGroupId,
        group_name: formData.groupName,
        role_ids: selectedRoleIds,
        allow_inherit_roles: formData.allowInheritRoles ?? allowInheritRoles,
      });

      message.success(t('common.updateSuccess'));
      onSuccess();
      setVisible(false);
      resetRoleState();
    } catch (error: any) {
      if (error.errorFields && error.errorFields.length) {
        const firstFieldErrorMessage = error.errorFields[0].errors[0];
        message.error(firstFieldErrorMessage || t('common.valFailed'));
      } else {
        const backendMessage = error instanceof Error ? error.message.trim() : '';
        message.error(backendMessage && backendMessage !== 'Request failed' ? backendMessage : t('common.saveFailed'));
      }
      console.error('Failed to update group:', error);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleAllowInheritRolesChange = (checked: boolean) => {
    setAllowInheritRoles(checked);
    formRef.current?.setFieldsValue({ allowInheritRoles: checked });
  };

  const handleOwnRoleChange = (roleIds: React.Key[]) => {
    setSelectedRoleIds(roleIds.map((roleId) => Number(roleId)).filter((roleId) => Number.isFinite(roleId)));
  };

  const parentLabel = parentPath === undefined
    ? dash
    : parentPath
      ? parentPath
      : t('system.group.rootOrganization');

  const kindLabel = syncSource != null
    ? t('system.user.detail.syncedGroup')
    : isVirtual
      ? t('system.user.detail.virtualGroup')
      : t('system.user.detail.normalGroup');

  return (
    <Drawer
      title={t('system.group.editGroup')}
      width={USER_EDIT_DRAWER_WIDTH}
      open={visible}
      onClose={handleCancel}
      destroyOnClose
      classNames={{
        wrapper: '!shadow-none',
        header: '!px-6 !pt-4 !pb-4 [&_.ant-drawer-title]:text-base [&_.ant-drawer-title]:font-semibold',
        body: '!px-6 !pt-6 !pb-5',
        footer: '!px-6 !py-3 border-t border-[var(--color-border-1)]',
      }}
      footer={(
        <div className="flex justify-end gap-2">
          <Button onClick={handleCancel} disabled={isSubmitting}>
            {t('common.cancel')}
          </Button>
          <Button type="primary" onClick={handleConfirm} loading={isSubmitting}>
            {t('common.confirm')}
          </Button>
        </div>
      )}
    >
      <Form
        ref={formRef}
        layout="vertical"
        className="[&_.ant-form-item-label]:pb-2 [&_.ant-form-item-label>label]:!text-sm [&_.ant-form-item-label>label]:!font-normal [&_.ant-form-item-label>label]:!leading-[22px] [&_.ant-form-item-label>label]:!text-[var(--color-text-2)]"
      >
        <Form.Item
          name="groupName"
          label={t('system.group.form.name')}
          className="mb-5"
          rules={[{ required: true, message: t('common.inputRequired') }]}
        >
          <Input
            placeholder={`${t('common.inputMsg')}${t('system.group.form.name')}`}
            disabled={!canRename}
          />
        </Form.Item>

        <div className="grid grid-cols-2 gap-x-4">
          <div className="min-w-0">
            <div className={fieldLabelClass}>
              {t('system.group.parentOrganization')}
            </div>
            <div title={parentLabel} className={fieldValueClass}>
              {parentLabel}
            </div>
          </div>
          <div className="min-w-0">
            <div className={fieldLabelClass}>
              {t('system.group.organizationKind')}
            </div>
            <div className="flex h-[22px] items-center">
              <span className={orgKindChipClass(orgKindOf(syncSource, isVirtual), 'field')}>{kindLabel}</span>
            </div>
          </div>
        </div>

        <div className={`${fieldLabelClass} mt-6 flex items-center gap-1`}>
          <span>{t('system.group.organizationRoles')}</span>
          <Tooltip title={t('system.group.organizationRolesTooltip')}>
            <InfoCircleOutlined className="text-[14px] text-[var(--color-text-3)]" />
          </Tooltip>
        </div>
        <Form.Item
          name="allowInheritRoles"
          valuePropName="checked"
          className="!mb-4 [&_.ant-form-item-control-input]:!min-h-0"
        >
          <Checkbox
            className="text-sm leading-[22px] text-[var(--color-text-1)]"
            onChange={(event) => handleAllowInheritRolesChange(event.target.checked)}
          >
            {t('system.group.allowInheritRoles')}
          </Checkbox>
        </Form.Item>

        <UserRolePermissionTab
          userKind="normal"
          canEditPlatformIdentities={false}
          roleTreeData={roleTreeData}
          personalRoleIds={selectedRoleIds}
          organizationRoleIds={inheritedRoleIds}
          organizationRoleSourceMap={inheritedRoleSourceMap}
          roleLoading={roleLoading}
          onUserKindChange={() => undefined}
          onRoleChange={handleOwnRoleChange}
          onRefreshRoleTree={fetchAvailableRoles}
        />
      </Form>
    </Drawer>
  );
});

GroupEditModal.displayName = 'GroupEditModal';
export default GroupEditModal;
