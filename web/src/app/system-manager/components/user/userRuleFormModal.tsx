'use client';

import React, { useEffect, useMemo } from 'react';
import { Button, Drawer, Form, Input, Select, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { USER_RULE_FORM_DRAWER_WIDTH } from './userDrawerVisual';
import PermissionRule from '@/app/system-manager/components/application/permissionRule';
import { useModuleConfig } from '@/app/system-manager/hooks/useDataManagement';
import { isUnconfiguredRuleRange } from '@/app/system-manager/utils/ruleRange';
import {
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
  onCancel: () => void;
  onCreate?: (values: {
    name: string;
    description: string;
    app: string;
    permissionRule: Record<string, unknown>;
  }) => void | Promise<void>;
}

function RulePermissionField({
  value,
  onChange,
  spinning,
  previewUnconfigured,
  showPermissionRule,
  unconfiguredText,
  orgId,
  app,
  modulesForRule,
  moduleConfigs,
  preview,
}: {
  value?: Record<string, unknown>;
  onChange?: (value: Record<string, unknown>) => void;
  spinning: boolean;
  previewUnconfigured: boolean;
  showPermissionRule: boolean;
  unconfiguredText: string;
  orgId: string;
  app: string;
  modulesForRule: string[];
  moduleConfigs: ModuleItem[];
  preview: boolean;
}) {
  return (
    <Spin spinning={spinning} data-testid="rule-permission-spin">
      <div className="min-h-[200px]">
        {previewUnconfigured ? (
          <div className="text-sm text-[var(--color-text-3)]">{unconfiguredText}</div>
        ) : showPermissionRule ? (
          <PermissionRule
            key={`${orgId}-${app}`}
            value={value}
            modules={modulesForRule}
            moduleConfigs={moduleConfigs}
            formGroupId={orgId}
            clientId={app}
            preview={preview}
            onChange={onChange}
          />
        ) : null}
      </div>
    </Spin>
  );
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
  onCancel,
  onCreate,
}) => {
  const { t } = useTranslation();
  const [form] = Form.useForm();
  const watchedApp = Form.useWatch('app', form);
  const effectiveApp = mode === 'create' ? (watchedApp || '') : app;
  const { supportedModules, moduleConfigs, fetchAppModules, moduleConfigLoading } = useModuleConfig({
    clientId: open && effectiveApp ? effectiveApp : null,
  });
  const defaults = useMemo(
    () => createDefaultPermissionRule(supportedModules, moduleConfigs),
    [moduleConfigs, supportedModules],
  );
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
  const showPermissionRule = open && !!effectiveApp && !previewUnconfigured && !moduleConfigLoading && modulesForRule.length > 0;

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
      app: mode === 'create' ? (app || undefined) : undefined,
      name: rule?.name || '',
      description: rule?.description || '',
    });
  }, [app, form, mode, open, rule]);

  useEffect(() => {
    if (!open) {
      return;
    }
    form.setFieldsValue({
      permissionRule: formRulesFromData(rule, mode === 'preview' ? {} : defaults),
    });
  }, [defaults, form, mode, open, rule]);

  const submit = () => {
    form.validateFields().then((values) => {
      const nextApp = mode === 'create' ? values.app : app;
      onCreate?.({
        name: values.name,
        description: values.description || '',
        app: nextApp,
        permissionRule: values.permissionRule || {},
      });
    });
  };

  return (
    <Drawer
      title={
        mode === 'preview'
          ? t('system.user.form.previewRule')
          : mode === 'edit'
            ? t('system.user.form.editRule')
            : t('system.user.form.createRule')
      }
      open={open}
      width={USER_RULE_FORM_DRAWER_WIDTH}
      destroyOnClose
      onClose={onCancel}
      footer={mode === 'preview' ? null : (
        <div className="flex justify-end gap-2">
          <Button onClick={onCancel}>{t('common.cancel')}</Button>
          <Button type="primary" loading={confirmLoading} onClick={submit}>
            {t('common.confirm')}
          </Button>
        </div>
      )}
    >
      <div className="mb-3 text-sm text-[var(--color-text-2)]">
        {t('common.organization')}: {orgName}
        {mode !== 'create' ? ` / ${t('system.permission.app')}: ${app}` : ''}
      </div>
      <Form form={form} layout="vertical" disabled={mode === 'preview'}>
        {mode === 'create' ? (
          <Form.Item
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
        <Form.Item
          name="name"
          label={t('common.name')}
          rules={[{ required: true, message: `${t('common.inputMsg')}${t('common.name')}` }]}
        >
          <Input />
        </Form.Item>
        <Form.Item name="description" label={t('system.data.description')}>
          <Input.TextArea rows={3} />
        </Form.Item>
        <Form.Item name="permissionRule" label={t('system.permission.dataPermissionRule')}>
          <RulePermissionField
            spinning={open && !previewUnconfigured && moduleConfigLoading}
            previewUnconfigured={previewUnconfigured}
            showPermissionRule={showPermissionRule}
            unconfiguredText={t('system.user.form.ruleRangeUnconfigured')}
            orgId={orgId}
            app={effectiveApp}
            modulesForRule={modulesForRule}
            moduleConfigs={moduleConfigs}
            preview={mode === 'preview'}
          />
        </Form.Item>
      </Form>
    </Drawer>
  );
};

export default UserRuleFormModal;
