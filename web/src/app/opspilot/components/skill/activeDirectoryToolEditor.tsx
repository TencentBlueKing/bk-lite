'use client';

import React, { forwardRef } from 'react';
import { Input, InputNumber, Switch, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useSkillApi } from '@/app/opspilot/api/skill';
import {
  accountChoicePatch,
  incompleteVaultSlot,
} from '@/app/opspilot/utils/toolCredentialSlots';
import { ConnectionAccountFields } from './toolCredentialPicker';
import { InstanceEditor, type EditorProps, type EditorHandle } from './tool-editor/InstanceEditor';
import {
  AD_FETCH_LIMIT_CEILING, AD_FETCH_LIMIT_DEFAULT, AUTO_NAME_PREFIX,
  getDefaultInstance, parseActiveDirectoryToolConfig, serializeActiveDirectoryToolConfig,
  type ActiveDirectoryInstanceFormValue,
} from '@/app/opspilot/utils/toolConnections/activeDirectory';

export { parseActiveDirectoryToolConfig };
export type { ActiveDirectoryInstanceFormValue, ActiveDirectoryTestStatus } from '@/app/opspilot/utils/toolConnections/activeDirectory';

function sslChange(port: number, use_ssl: boolean) {
  if (use_ssl && (port === 389 || !port)) return { use_ssl, port: 636 };
  if (!use_ssl && (port === 636 || !port)) return { use_ssl, port: 389 };
  return { use_ssl };
}

export type ActiveDirectoryToolEditorHandle = EditorHandle;

const ActiveDirectoryToolEditor = forwardRef<EditorHandle, EditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { testAdConnection } = useSkillApi();

  const submit = (instances: ActiveDirectoryInstanceFormValue[]) => {
    if (instances.some((inst) => !inst.host.trim())) {
      message.error(t('tool.activedirectory.hostRequired'));
      return false;
    }
    if (instances.some((inst) => incompleteVaultSlot('activedirectory', inst))) {
      message.error(t('tool.credential.required', '请选择凭据'));
      return false;
    }
    if (instances.some((inst) => inst.credential_source !== 'vault' && !inst.bind_dn.trim())) {
      message.error(t('tool.activedirectory.bindDnRequired'));
      return false;
    }
    if (instances.some((inst) => inst.credential_source !== 'vault' && !inst.bind_password)) {
      message.error(t('tool.activedirectory.passwordRequired'));
      return false;
    }
    if (instances.some((inst) => !inst.base_dn.trim())) {
      message.error(t('tool.activedirectory.baseDnRequired'));
      return false;
    }
    const trimmed = instances.map((inst) => ({
      ...inst,
      name: inst.name.trim(),
      host: inst.host.trim(),
      bind_dn: inst.bind_dn.trim(),
      base_dn: inst.base_dn.trim(),
      ca_cert: inst.ca_cert.trim(),
    }));
    onSave(serializeActiveDirectoryToolConfig(trimmed));
    return true;
  };

  return (
    <InstanceEditor<ActiveDirectoryInstanceFormValue>
      editorRef={ref}
      tool="activedirectory"
      prefix={AUTO_NAME_PREFIX}
      read={() => parseActiveDirectoryToolConfig(initialKwargs)}
      create={getDefaultInstance}
      describe={(row) => row.host ? `${row.host}:${row.port}` : ''}
      submit={submit}
      test={testAdConnection}
    >
      {({ row, change, patch, locked, report }) => (
        <>
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.fetchLimit')}</div>
            <div className="w-40">
              <InputNumber
                className="w-full"
                style={{ width: '100%' }}
                min={1}
                max={AD_FETCH_LIMIT_CEILING}
                value={row.fetch_limit}
                placeholder={String(AD_FETCH_LIMIT_DEFAULT)}
                onChange={(value) => patch({ fetch_limit: typeof value === 'number' ? value : null, testStatus: row.testStatus })}
              />
            </div>
            <div className="mt-1 text-xs text-[var(--color-text-4)]">{t('tool.activedirectory.fetchLimitHint')}</div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.host')}</div>
              <Input
                disabled={locked}
                value={row.host}
                onChange={(e) => change('host', e.target.value)}
                placeholder={t('tool.activedirectory.hostPlaceholder')}
              />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.port')}</div>
              <InputNumber
                disabled={locked}
                style={{ width: '100%' }}
                value={row.port}
                min={1}
                max={65535}
                onChange={(v) => change('port', v ?? (row.use_ssl ? 636 : 389))}
                placeholder={row.use_ssl ? '636' : '389'}
              />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Switch
              size="small"
              checked={row.use_ssl}
              onChange={(checked) => patch(sslChange(row.port, checked))}
            />
            <span>{t('tool.activedirectory.useSsl')}</span>
          </div>
          {row.use_ssl ? (
            <>
              <div>
                <div className="flex items-center gap-2">
                  <Switch
                    size="small"
                    checked={row.verify_cert}
                    onChange={(checked) => change('verify_cert', checked)}
                  />
                  <span>{t('tool.activedirectory.verifyCert')}</span>
                </div>
                <div className="mt-1 text-xs text-[var(--color-text-4)]">{t('tool.activedirectory.verifyCertHint')}</div>
              </div>
              {row.verify_cert ? (
                <div>
                  <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.caCert')}</div>
                  <Input.TextArea
                    value={row.ca_cert}
                    onChange={(e) => change('ca_cert', e.target.value)}
                    placeholder={t('tool.activedirectory.caCertPlaceholder')}
                    rows={4}
                    className="font-mono text-xs"
                  />
                  <div className="mt-1 text-xs text-[var(--color-text-4)]">{t('tool.activedirectory.caCertHint')}</div>
                </div>
              ) : null}
            </>
          ) : null}
          <ConnectionAccountFields
            tool="activedirectory"
            source={row.credential_source}
            credentialId={row.credential_id}
            credentialName={row.credential_name}
            onChoice={(choice) => patch(accountChoicePatch('activedirectory', choice))}
            onUnavailable={(value) => report('account', value)}
          >
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.bindDn')}</div>
              <Input
                value={row.bind_dn}
                onChange={(e) => change('bind_dn', e.target.value)}
                placeholder={t('tool.activedirectory.bindDnPlaceholder')}
              />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.password')}</div>
              <Input.Password
                value={row.bind_password}
                onChange={(e) => change('bind_password', e.target.value)}
                placeholder={t('tool.activedirectory.passwordPlaceholder')}
              />
            </div>
          </ConnectionAccountFields>
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.activedirectory.baseDn')}</div>
            <Input
              disabled={locked}
              value={row.base_dn}
              onChange={(e) => change('base_dn', e.target.value)}
              placeholder={t('tool.activedirectory.baseDnPlaceholder')}
            />
            <div className="mt-1 text-xs text-[var(--color-text-4)]">{t('tool.activedirectory.baseDnHint')}</div>
          </div>
        </>
      )}
    </InstanceEditor>
  );
});

ActiveDirectoryToolEditor.displayName = 'ActiveDirectoryToolEditor';
export default ActiveDirectoryToolEditor;
