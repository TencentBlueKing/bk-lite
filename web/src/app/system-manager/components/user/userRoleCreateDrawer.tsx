'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Drawer, Dropdown, Form, Input, Select, message } from 'antd';
import { DownOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useMenus } from '@/context/menus';
import { useRoleApi } from '@/app/system-manager/api/application';
import { invalidateAppMenus } from '@/context/permissions';
import { localizePermissionMenus } from '@/app/system-manager/utils/permissionMenuTitles';
import { copyRoleWithMenus } from '@/app/system-manager/hooks/useRolePageData';
import type { Menu } from '@/app/system-manager/types/application';
import {
  allCheckedKeys,
  checkedKeysToStoredMenus,
  copiedRoleCheckedKeys,
  viewOnlyCheckedKeys,
} from '@/app/system-manager/utils/roleMenuCheckedKeys';
import OperateModal from '@/components/operate-modal';
import UserRoleMenuGrid from './userRoleMenuGrid';
import { USER_ROLE_CREATE_DRAWER_WIDTH } from './userDrawerVisual';
import { extractTextFromTitle, resolveRoleTreeLabel } from '@/app/system-manager/utils/roleTreeUtils';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';

export interface RoleCreateContext {
  appKey: string;
  appLabel: string;
  mode?: 'create' | 'edit';
  editingRoleId?: number;
  templateRoleId?: number;
  siblingRoles: Array<{ id: number; name: string }>;
}

interface UserRoleCreateDrawerProps {
  open: boolean;
  context: RoleCreateContext | null;
  onClose: () => void;
  onCreated: (roleId: number, roleName: string) => void;
  onUpdated?: (roleId: number, roleName: string) => void;
}

const UserRoleCreateDrawer: React.FC<UserRoleCreateDrawerProps> = ({
  open,
  context,
  onClose,
  onCreated,
  onUpdated,
}) => {
  const { t } = useTranslation();
  const { configMenus } = useMenus();
  const { getAllMenus, getRoleMenus, getRoles, addRole, updateRole, setRoleMenus } = useRoleApi();
  const getAllMenusRef = useRef(getAllMenus);
  const getRoleMenusRef = useRef(getRoleMenus);
  const getRolesRef = useRef(getRoles);
  getAllMenusRef.current = getAllMenus;
  getRoleMenusRef.current = getRoleMenus;
  getRolesRef.current = getRoles;
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [copying, setCopying] = useState(false);
  const [copyOpen, setCopyOpen] = useState(false);
  const [copyRoleId, setCopyRoleId] = useState<number | null>(null);
  const copySeqRef = useRef(0);
  const [submitting, setSubmitting] = useState(false);
  const [menuData, setMenuData] = useState<Menu[]>([]);
  const [checkedKeys, setCheckedKeys] = useState<Record<string, string[]>>({});

  useEffect(() => {
    if (!open || !context) {
      setCopyOpen(false);
      setCopyRoleId(null);
      return;
    }
    setCopyOpen(false);
    setCopyRoleId(null);
    let cancelled = false;
    form.resetFields();
    const seedRoleId = context.editingRoleId ?? context.templateRoleId;
    const seedName = context.siblingRoles.find((role) => role.id === seedRoleId)?.name;
    form.setFieldsValue({
      roleName: context.mode === 'edit' ? seedName : undefined,
    });
    setLoading(true);
    const load = async () => {
      const menus = await getAllMenusRef.current({ params: { client_id: context.appKey } });
      if (cancelled) {
        return;
      }
      const nextMenus = Array.isArray(menus) ? menus : [];
      setMenuData(nextMenus);
      if (context.mode === 'edit' && context.editingRoleId) {
        const roles = await getRolesRef.current({ client_id: context.appKey });
        const current = Array.isArray(roles)
          ? roles.find((role: { id: number }) => role.id === context.editingRoleId)
          : undefined;
        if (!cancelled) {
          form.setFieldsValue({
            roleName: current?.name ?? seedName,
            description: current?.description ?? '',
          });
        }
      }
      if (seedRoleId) {
        const sourceName = context.siblingRoles.find((role) => role.id === seedRoleId)?.name;
        const stored = await getRoleMenusRef.current({ params: { role_id: seedRoleId } });
        if (!cancelled) {
          setCheckedKeys(copiedRoleCheckedKeys(
            sourceName,
            nextMenus,
            Array.isArray(stored) ? stored.map(String) : [],
          ));
        }
      } else {
        setCheckedKeys({});
      }
    };
    load()
      .catch(() => {
        if (!cancelled) {
          setMenuData([]);
          setCheckedKeys({});
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [context, form, open]);

  const localizedMenus = useMemo(
    () => (context ? localizePermissionMenus(menuData, configMenus, context.appKey) : []),
    [configMenus, context, menuData],
  );
  const copySources = (context?.siblingRoles || []).filter(
    (role) => context?.mode !== 'edit' || role.id !== context.editingRoleId,
  );

  const copyFromRole = async (roleId: number) => {
    const seq = copySeqRef.current + 1;
    copySeqRef.current = seq;
    setCopying(true);
    try {
      const sourceName = context?.siblingRoles.find((role) => role.id === roleId)?.name;
      const stored = await getRoleMenusRef.current({ params: { role_id: roleId } });
      if (seq !== copySeqRef.current) {
        return;
      }
      setCheckedKeys(copiedRoleCheckedKeys(
        sourceName,
        menuData,
        Array.isArray(stored) ? stored.map(String) : [],
      ));
    } catch {
      if (seq !== copySeqRef.current) {
        return;
      }
      setCheckedKeys({});
    } finally {
      if (seq === copySeqRef.current) {
        setCopying(false);
      }
    }
  };

  const submit = async () => {
    if (!context) {
      return;
    }
    const values = await form.validateFields();
    setSubmitting(true);
    try {
      if (context.mode === 'edit' && context.editingRoleId) {
        await updateRole({
          role_id: context.editingRoleId,
          role_name: values.roleName,
          description: values.description ?? '',
        });
        await setRoleMenus({
          role_id: context.editingRoleId,
          role_name: values.roleName,
          menus: checkedKeysToStoredMenus(checkedKeys),
        });
        invalidateAppMenus();
        message.success(t('common.updateSuccess'));
        onUpdated?.(context.editingRoleId, values.roleName);
        onClose();
        return;
      }
      const result = await copyRoleWithMenus({
        clientId: context.appKey,
        name: values.roleName,
        description: values.description ?? '',
        menus: checkedKeysToStoredMenus(checkedKeys),
        addRole,
        setRoleMenus,
      });
      if (result.menusSaved) {
        invalidateAppMenus();
        message.success(t('system.user.form.roleCreatedGrantOnSave'));
      } else {
        message.warning(t('system.role.copyMenusFailed'));
      }
      onCreated(result.created.id, result.created.name);
      onClose();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Drawer
      title={t(context?.mode === 'edit' ? 'system.role.updateRole' : 'system.user.form.createRole')}
      open={open}
      width={USER_ROLE_CREATE_DRAWER_WIDTH}
      destroyOnClose
      onClose={onClose}
      footer={
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="primary" loading={submitting} onClick={() => void submit()}>
            {t(context?.mode === 'edit' ? 'common.save' : 'system.user.form.createAndGrantUser')}
          </Button>
        </div>
      }
    >
      <Form form={form} layout="vertical">
        <Form.Item
          name="roleName"
          label={t('common.name')}
          rules={[{ required: true, message: `${t('common.inputMsg')}${t('common.name')}` }]}
        >
          <Input />
        </Form.Item>
        <Form.Item name="description" label={t('system.role.description')}>
          <Input.TextArea rows={2} />
        </Form.Item>
      </Form>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1">
        <Button
          type="link"
          size="small"
          className="h-auto p-0"
          loading={copying}
          disabled={copySources.length === 0}
          onClick={() => {
            setCopyRoleId(null);
            setCopyOpen(true);
          }}
        >
          {t('system.user.form.copyExistingRoleMenus')}
        </Button>
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              { key: 'view', label: t('system.user.form.selectAllView') },
              { key: 'all', label: t('common.selectAll') },
              { key: 'clear', label: t('common.clear') },
            ],
            onClick: ({ key }) => {
              if (key === 'view') {
                setCheckedKeys(viewOnlyCheckedKeys(menuData));
                return;
              }
              if (key === 'all') {
                setCheckedKeys(allCheckedKeys(menuData));
                return;
              }
              setCheckedKeys({});
            },
          }}
        >
          <Button type="link" size="small" className="!inline-flex !w-fit !flex-none h-auto items-center gap-1 p-0 [&>span]:!w-auto [&>span]:!flex-none">
            {t('system.user.form.menuQuickActions')}
            <DownOutlined className="text-[10px]" />
          </Button>
        </Dropdown>
      </div>
      <UserRoleMenuGrid
        menus={localizedMenus}
        checkedKeys={checkedKeys}
        onChange={setCheckedKeys}
        loading={loading || copying}
      />
      <OperateModal
        title={t('system.user.form.copyExistingRoleMenus')}
        open={copyOpen}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        okButtonProps={{ disabled: copyRoleId == null || copying, loading: copying }}
        onOk={() => {
          if (copyRoleId == null) {
            return;
          }
          setCopyOpen(false);
          void copyFromRole(copyRoleId);
        }}
        onCancel={() => setCopyOpen(false)}
      >
        <Select
          className="w-full"
          showSearch
          optionFilterProp="label"
          value={copyRoleId ?? undefined}
          placeholder={`${t('common.selectMsg')}${t('system.role.title')}`}
          options={copySources.map((role) => ({
            value: role.id,
            label: role.name,
          }))}
          onChange={setCopyRoleId}
        />
      </OperateModal>
    </Drawer>
  );
};

export function siblingRolesOf(appNode: TreeDataNode, t: (key: string, fallback?: string) => string): Array<{ id: number; name: string }> {
  return (appNode.children || []).map((role) => ({
    id: Number(role.key),
    name: extractTextFromTitle(resolveRoleTreeLabel(role, t)),
  }));
}

export default UserRoleCreateDrawer;
