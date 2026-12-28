'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Drawer, Form, Input, Modal, Select, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import GroupTreeSelect from '@/components/group-tree-select';
import { USER_RULE_FORM_DRAWER_WIDTH, USER_SECTION_TITLE } from './userDrawerVisual';
import PermissionRule, { PermissionSectionHeading } from '@/app/system-manager/components/application/permissionRule';
import { useModuleConfig, type RuleFormSubmitValues } from '@/app/system-manager/hooks/useDataManagement';
import { useUserInfoContext } from '@/context/userInfo';
import { isUnconfiguredRuleRange } from '@/app/system-manager/utils/ruleRange';
import {
  catalogFromStoredRules,
  convertApiDataToFormData,
  convertApiDataToFormDataRecursive,
  createDefaultPermissionRule,
} from '@/app/system-manager/utils/permissionTreeUtils';
import type { ModuleItem } from '@/app/system-manager/constants/application';
import type { DataItem, PermissionRuleItem } from '@/app/system-manager/types/permission';

interface AppOption {
  value: string;
  label: string;
}

interface UserRuleFormModalProps {
  open: boolean;
  mode: 'create' | 'preview' | 'edit';
  app: string;
  orgId: string;
  orgName: string;
  appOptions?: AppOption[];
  rule?: DataItem | null;
  confirmLoading?: boolean;
  orgLocked?: boolean;
  appLocked?: boolean;
  defaultGroupId?: string;
  onCancel: () => void;
  onEdit?: () => void;
  onCreate?: (values: RuleFormSubmitValues) => void | Promise<void>;
}

function RulePermissionField({
  value,
  onChange,
  spinning,
  previewUnconfigured,
  showPermissionRule,
  unconfiguredText,
  orgId,
  orgName,
  app,
  modulesForRule,
  moduleConfigs,
  preview,
  permissionEpoch,
  onMount,
}: {
  value?: Record<string, unknown>;
  onChange?: (value: Record<string, unknown>) => void;
  spinning: boolean;
  previewUnconfigured: boolean;
  showPermissionRule: boolean;
  unconfiguredText: string;
  orgId: string;
  orgName?: string;
  app: string;
  modulesForRule: string[];
  moduleConfigs: ModuleItem[];
  preview: boolean;
  permissionEpoch: number;
  onMount?: () => void;
}) {
  React.useEffect(() => {
    onMount?.();
  }, [onMount]);
  return (
    <Spin spinning={spinning} data-testid="rule-permission-spin">
      <div className="min-h-[200px]">
        {previewUnconfigured ? (
          <>
            <div className="mb-2"><PermissionSectionHeading /></div>
            <div className="text-sm text-[var(--color-text-3)]">{unconfiguredText}</div>
          </>
        ) : showPermissionRule ? (
          <PermissionRule
            key={`${app}:${orgId}:${permissionEpoch}`}
            value={value}
            modules={modulesForRule}
            moduleConfigs={moduleConfigs}
            formGroupId={orgId}
            formGroupName={orgName}
            clientId={app}
            preview={preview}
            onChange={onChange}
          />
        ) : (
          <div className="mb-2"><PermissionSectionHeading /></div>
        )}
      </div>
    </Spin>
  );
}

function sortSnapshotValue(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(sortSnapshotValue);
  }
  if (value && typeof value === 'object') {
    return Object.keys(value as Record<string, unknown>).sort().reduce<Record<string, unknown>>((result, key) => {
      result[key] = sortSnapshotValue((value as Record<string, unknown>)[key]);
      return result;
    }, {});
  }
  return value;
}

function ruleFormSnapshot(values: {
  name: string;
  description: string;
  groupId: string;
  permissionRule: unknown;
}): string {
  return JSON.stringify(sortSnapshotValue(values));
}

function formRulesFromData(data: DataItem | null | undefined, defaults: Record<string, unknown>): Record<string, unknown> {
  if (!data?.rules) {
    return defaults;
  }
  const formatted: Record<string, unknown> = {};
  Object.keys(data.rules).forEach((moduleKey) => {
    const moduleRules = data.rules[moduleKey];
    const hasNested = typeof moduleRules === 'object'
      && !Array.isArray(moduleRules)
      && Object.values(moduleRules).some((value) => Array.isArray(value) || (value && typeof value === 'object'));
    formatted[moduleKey] = hasNested
      ? convertApiDataToFormDataRecursive(moduleRules)
      : convertApiDataToFormData((Array.isArray(moduleRules) ? moduleRules : []) as PermissionRuleItem[]);
  });
  return { ...defaults, ...formatted };
}

const UserRuleFormModal: React.FC<UserRuleFormModalProps> = ({
  open,
  mode,
  app,
  orgId,
  orgName,
  appOptions = [],
  rule,
  confirmLoading = false,
  orgLocked = true,
  appLocked = false,
  defaultGroupId = '',
  onCancel,
  onEdit,
  onCreate,
}) => {
  const { t } = useTranslation();
  const { groups } = useUserInfoContext();
  const [form] = Form.useForm();
  const formBodyRef = useRef<HTMLDivElement>(null);
  const watchedApp = Form.useWatch('app', form);
  const watchedGroupId = Form.useWatch('groupId', form);
  const watchedPermissionRule = Form.useWatch('permissionRule', form);
  const effectiveApp = appLocked || mode !== 'create' ? app : (watchedApp || '');
  const effectiveOrgId = orgLocked ? orgId : String(watchedGroupId || orgId || '');
  const [committedOrgId, setCommittedOrgId] = useState(effectiveOrgId);
  const [orgSwitchOpen, setOrgSwitchOpen] = useState(false);
  const [dirtyCloseOpen, setDirtyCloseOpen] = useState(false);
  const [permissionEpoch, setPermissionEpoch] = useState(0);
  const pendingOrgRef = useRef('');
  const baselineRef = useRef('');
  const permissionRuleReadyRef = useRef(false);
  const clearedByOrgSwitchRef = useRef(false);
  const ruleOrgId = orgLocked ? orgId : committedOrgId;
  const resolvedOrgName = groups.find((group) => String(group.id) === String(ruleOrgId))?.name || orgName || '';
  const { supportedModules, moduleConfigs, fetchAppModules, moduleConfigLoading, moduleConfigError } = useModuleConfig({
    clientId: open && effectiveApp ? effectiveApp : null,
    suppressErrorNotification: true,
    groupId: ruleOrgId ? String(ruleOrgId) : undefined,
  });
  const defaults = useMemo(
    () => createDefaultPermissionRule(supportedModules, moduleConfigs),
    [moduleConfigs, supportedModules],
  );
  const previewCatalog = useMemo(() => {
    if (moduleConfigs.length > 0) {
      return moduleConfigs;
    }
    if (mode === 'preview' && rule?.rules) {
      return catalogFromStoredRules(rule.rules as Record<string, unknown>);
    }
    return moduleConfigs;
  }, [mode, moduleConfigs, rule]);
  const modulesForRule = useMemo(() => {
    if (supportedModules.length > 0) {
      return supportedModules;
    }
    if (mode === 'preview' && rule?.rules) {
      return Object.keys(rule.rules);
    }
    return [];
  }, [mode, rule, supportedModules]);
  const previewUnconfigured = mode === 'preview' && isUnconfiguredRuleRange(rule?.rules);
  const catalogUnavailable = open && !!effectiveApp && !moduleConfigLoading && moduleConfigError;
  const showPermissionRule = open && !!effectiveApp && !previewUnconfigured && !moduleConfigLoading && modulesForRule.length > 0;

  const hasConfiguredGrants = (rules: Record<string, unknown> | undefined) => {
    if (!rules) {
      return false;
    }
    const walk = (node: unknown): boolean => {
      if (!node || typeof node !== 'object') {
        return false;
      }
      const record = node as { allEnabled?: boolean; specificData?: unknown[]; conditionData?: unknown[]; type?: string };
      if (record.type) {
        return Boolean(record.allEnabled)
          || (Array.isArray(record.specificData) && record.specificData.length > 0)
          || (Array.isArray(record.conditionData) && record.conditionData.length > 0);
      }
      return Object.values(record).some((value) => walk(value));
    };
    return Object.values(rules).some((value) => walk(value));
  };

  useEffect(() => {
    if (open && effectiveApp) {
      void fetchAppModules();
    }
  }, [effectiveApp, fetchAppModules, open]);

  useEffect(() => {
    if (!open) {
      return;
    }
    form.setFieldsValue({
      app: !appLocked && mode === 'create' ? (app || undefined) : undefined,
      groupId: orgLocked
        ? (orgId || rule?.group_id || defaultGroupId || undefined)
        : (rule?.group_id || defaultGroupId || undefined),
      name: rule?.name || '',
      description: rule?.description || '',
    });
  }, [app, appLocked, defaultGroupId, form, mode, open, orgId, orgLocked, rule]);

  useEffect(() => {
    if (!open) {
      return;
    }
    form.setFieldsValue({
      permissionRule: formRulesFromData(rule, mode === 'preview' ? {} : defaults),
    });
    const nextCommitted = String(
      orgLocked ? (orgId || rule?.group_id || defaultGroupId || '') : (rule?.group_id || defaultGroupId || orgId || ''),
    );
    setCommittedOrgId(nextCommitted);
    setOrgSwitchOpen(false);
    setDirtyCloseOpen(false);
    setPermissionEpoch(0);
    pendingOrgRef.current = '';
    clearedByOrgSwitchRef.current = false;
    baselineRef.current = ruleFormSnapshot({
      name: rule?.name || '',
      description: rule?.description || '',
      groupId: nextCommitted,
      permissionRule: formRulesFromData(rule, mode === 'preview' ? {} : defaults),
    });
  }, [defaults, defaultGroupId, form, mode, open, orgId, orgLocked, rule]);

  useEffect(() => {
    if (!open) {
      permissionRuleReadyRef.current = false;
      return;
    }
    if (!showPermissionRule) {
      permissionRuleReadyRef.current = false;
      return;
    }
    if (permissionRuleReadyRef.current || !rule?.rules) {
      return;
    }
    permissionRuleReadyRef.current = true;
    form.setFieldsValue({
      permissionRule: formRulesFromData(rule, mode === 'preview' ? {} : defaults),
    });
  }, [defaults, form, mode, open, rule, showPermissionRule]);

  const restorePermissionRuleAfterRemount = useCallback(() => {
    if (!open || form.getFieldValue('permissionRule') != null) {
      return;
    }
    form.setFieldsValue({
      permissionRule: clearedByOrgSwitchRef.current
        ? createDefaultPermissionRule(supportedModules, moduleConfigs)
        : formRulesFromData(rule, mode === 'preview' ? {} : defaults),
    });
  }, [defaults, form, mode, moduleConfigs, open, rule, supportedModules]);

  const requestClose = () => {
    if (mode === 'preview') {
      onCancel();
      return;
    }
    const current = ruleFormSnapshot({
      name: form.getFieldValue('name') || '',
      description: form.getFieldValue('description') || '',
      groupId: String(form.getFieldValue('groupId') || ''),
      permissionRule: form.getFieldValue('permissionRule') || {},
    });
    if (current === baselineRef.current) {
      onCancel();
      return;
    }
    setDirtyCloseOpen(true);
  };

  useEffect(() => {
    if (!open || orgLocked || mode === 'preview' || orgSwitchOpen) {
      return;
    }
    const nextOrg = String(watchedGroupId || '');
    if (!nextOrg || nextOrg === committedOrgId) {
      return;
    }
    const applySwitch = (orgIdToCommit: string) => {
      setCommittedOrgId(orgIdToCommit);
      form.setFieldsValue({
        permissionRule: createDefaultPermissionRule(supportedModules, moduleConfigs),
      });
      setPermissionEpoch((current) => current + 1);
    };
    if (!hasConfiguredGrants(watchedPermissionRule as Record<string, unknown> | undefined)) {
      clearedByOrgSwitchRef.current = true;
      applySwitch(nextOrg);
      return;
    }
    pendingOrgRef.current = nextOrg;
    setOrgSwitchOpen(true);
  }, [
    committedOrgId,
    form,
    mode,
    moduleConfigs,
    open,
    orgLocked,
    orgSwitchOpen,
    supportedModules,
    watchedGroupId,
    watchedPermissionRule,
  ]);

  const lockedAppLabel = appOptions.find((option) => option.value === app)?.label || app;

  const submit = () => {
    if (catalogUnavailable) {
      return;
    }
    form.validateFields().then((values) => {
      const nextApp = appLocked || mode !== 'create' ? app : values.app;
      const groupId = orgLocked ? orgId : String(values.groupId || '');
      const permissionRule = values.permissionRule || {};
      const permissionsUnchanged = mode === 'edit' && !!rule &&
        groupId === String(rule.group_id) &&
        ruleFormSnapshot({
          name: rule.name || '',
          description: rule.description || '',
          groupId,
          permissionRule,
        }) === baselineRef.current;
      onCreate?.({
        name: values.name,
        description: values.description || '',
        app: nextApp,
        groupId,
        permissionRule,
        ...(permissionsUnchanged ? { permissionsUnchanged } : {}),
      });
    }).catch(() => {
      window.setTimeout(() => {
        formBodyRef.current?.querySelector('.ant-form-item-has-error')?.scrollIntoView({
          block: 'center',
          behavior: 'smooth',
        });
      }, 0);
    });
  };

  return (
    <>
    <Drawer
      title={
        mode === 'preview'
          ? t('system.user.form.previewRule')
          : mode === 'edit'
            ? t('system.user.form.editRule')
            : t('system.user.form.createRule')
      }
      open={open}
      width={`min(${USER_RULE_FORM_DRAWER_WIDTH}px, 100vw)`}
      destroyOnClose
      classNames={{ body: '!overflow-auto' }}
      onClose={requestClose}
      footer={mode === 'preview' ? (
        onEdit ? (
          <div className="flex justify-end">
            <Button type="primary" onClick={onEdit}>{t('common.edit')}</Button>
          </div>
        ) : null
      ) : (
        <div className="flex justify-end gap-2">
          <Button onClick={requestClose}>{t('common.cancel')}</Button>
          <Button type="primary" loading={confirmLoading} disabled={catalogUnavailable} onClick={submit}>
            {t('common.save')}
          </Button>
        </div>
      )}
    >
      <div ref={formBodyRef}>
      <Form form={form} layout="vertical" disabled={mode === 'preview'}>
        <div className={USER_SECTION_TITLE}>{t('system.permission.basicInfoSection', '基础信息')}</div>
        <div className="grid grid-cols-1 gap-x-4 md:grid-cols-2">
          <Form.Item
            className="!mb-3"
            name="name"
            label={t('system.data.ruleName', '规则名称')}
            rules={[{ required: true, message: `${t('common.inputMsg')}${t('system.data.ruleName', '规则名称')}` }]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            className="!mb-3"
            name="groupId"
            label={t('system.data.group')}
            rules={[{ required: true, message: `${t('common.inputMsg')}${t('system.data.group')}` }]}
          >
            <GroupTreeSelect
              multiple={false}
              disabled={orgLocked || mode === 'preview'}
              showSearch
              placeholder={`${t('common.inputMsg')}${t('system.data.group')}`}
            />
          </Form.Item>
        </div>
        {!appLocked && mode !== 'create' ? (
          <Form.Item className="!mb-3" label={t('system.permission.app')}>
            <Input value={lockedAppLabel} disabled />
          </Form.Item>
        ) : null}
        {!appLocked && mode === 'create' ? (
          <Form.Item
            className="!mb-3"
            name="app"
            label={t('system.permission.app')}
            rules={[{ required: true, message: t('system.user.form.selectAppRequired') }]}
          >
            <Select
              className="w-full"
              placeholder={t('system.user.form.selectAppRequired')}
              options={appOptions}
            />
          </Form.Item>
        ) : null}
        <Form.Item className="!mb-4" name="description" label={t('system.data.description')}>
          <Input.TextArea rows={2} />
        </Form.Item>
        {catalogUnavailable || moduleConfigError ? (
          <div className="mb-2 flex items-center gap-2">
            <p className="text-sm text-[var(--color-danger)]">
              {mode === 'preview'
                ? t('system.permission.catalogPreviewFallback', '资源目录加载失败，当前仅展示已保存的授权信息')
                : t('system.permission.catalogLoadFailed', '资源目录加载失败，请重试')}
            </p>
            <Button size="small" onClick={() => { void fetchAppModules(); }}>
              {t('system.permission.catalogReload', '重新加载')}
            </Button>
          </div>
        ) : null}
        <Form.Item
          key={`permission-rule:${ruleOrgId}:${permissionEpoch}`}
          className="!mb-0"
          name="permissionRule"
          preserve={false}
        >
          <RulePermissionField
            spinning={open && !previewUnconfigured && moduleConfigLoading}
            previewUnconfigured={previewUnconfigured}
            showPermissionRule={showPermissionRule}
            unconfiguredText={t('system.permission.noGrantScope', '未配置授权范围')}
            orgId={ruleOrgId}
            orgName={resolvedOrgName}
            app={effectiveApp}
            modulesForRule={modulesForRule}
            moduleConfigs={previewCatalog}
            preview={mode === 'preview'}
            permissionEpoch={permissionEpoch}
            onMount={restorePermissionRuleAfterRemount}
          />
        </Form.Item>
      </Form>
      </div>
    <Modal
      open={orgSwitchOpen}
      title={t('system.permission.switchOrgTitle', '切换所属组织')}
      centered
      okText={t('system.permission.switchOrgAction', '切换')}
      cancelText={t('common.cancel')}
      onOk={() => {
        const nextOrg = pendingOrgRef.current;
        pendingOrgRef.current = '';
        setOrgSwitchOpen(false);
        if (nextOrg) {
          clearedByOrgSwitchRef.current = true;
          setCommittedOrgId(nextOrg);
          form.setFieldsValue({
            permissionRule: createDefaultPermissionRule(supportedModules, moduleConfigs),
          });
          setPermissionEpoch((current) => current + 1);
        }
      }}
      onCancel={() => {
        pendingOrgRef.current = '';
        setOrgSwitchOpen(false);
        form.setFieldsValue({ groupId: committedOrgId });
      }}
    >
      {t('system.permission.switchOrgConfirm', '切换所属组织将清空当前授权配置，是否继续？')}
    </Modal>
    <Modal
      open={dirtyCloseOpen}
      title={t('system.permission.discardChangesTitle', '放弃修改')}
      centered
      okText={t('system.permission.discardChangesAction', '放弃')}
      cancelText={t('common.cancel')}
      okButtonProps={{ danger: true }}
      onOk={() => {
        setDirtyCloseOpen(false);
        onCancel();
      }}
      onCancel={() => setDirtyCloseOpen(false)}
    >
      {t('system.permission.discardChangesConfirm', '当前修改尚未保存，关闭后将丢失，是否放弃修改？')}
    </Modal>
    </Drawer>
    </>
  );
};

export default UserRuleFormModal;
