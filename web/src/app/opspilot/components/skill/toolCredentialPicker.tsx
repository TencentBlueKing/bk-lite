'use client';

import React, { useEffect, useState } from 'react';
import { Alert, Form, Input, Radio, Select } from 'antd';
import CredentialPicker from '@/components/credential-picker';
import { useTranslation } from '@/utils/i18n';
import {
  accountPicker,
  certificatePicker,
  mcpAuthTokenPicker,
  type AccountMode,
  type AccountSlot,
  type ConnectionTool,
  type CredentialSource,
  type PickerSlot,
} from '@/app/opspilot/utils/toolCredentialSlots';

const BOUND_NAME_FALLBACK = '已绑定凭据';

function useVisibleNames() {
  const [names, setNames] = useState<Map<string, string>>(new Map());
  const [loaded, setLoaded] = useState(false);
  return {
    names,
    loaded,
    onNamesResolved: (credentials: { credential_id: string; name: string }[]) => {
      setNames(new Map(credentials.map((item) => [item.credential_id, item.name])));
      setLoaded(true);
    },
    reset: () => setLoaded(false),
  };
}

export function ToolCredentialPicker({
  picker,
  source,
  credentialId,
  credentialName,
  onChoice,
  onUnavailable,
  label,
  sourceLabel,
}: {
  picker: PickerSlot;
  source: CredentialSource;
  credentialId: string;
  credentialName: string;
  onChoice: (choice: AccountSlot) => void;
  onUnavailable?: (locked: boolean) => void;
  label?: string;
  sourceLabel?: string;
}) {
  const { t } = useTranslation();
  const visible = useVisibleNames();
  const boundName = credentialName.trim() || t('tool.credential.boundName', BOUND_NAME_FALLBACK);
  const unavailable = visible.loaded && source === 'vault' && credentialId !== '' && !visible.names.has(credentialId);

  useEffect(() => {
    visible.reset();
  }, [picker.type, picker.category]);

  useEffect(() => {
    onUnavailable?.(unavailable);
  }, [onUnavailable, unavailable]);

  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1 text-sm text-[var(--color-text-2)]">{sourceLabel || t('tool.credential.source', '凭据类型')}</div>
        <Select
          className="w-full"
          value={source === 'vault' ? 'vault' : 'manual'}
          options={[
            { value: 'manual', label: t('tool.credential.manual', '手动填写') },
            { value: 'vault', label: t('tool.credential.vault', '凭据管理') },
          ]}
          onChange={(next) => {
            if (next === 'vault') {
              onChoice({
                source: 'vault',
                credentialId: source === 'vault' ? credentialId : '',
                credentialName: source === 'vault' ? credentialName : '',
              });
              return;
            }
            onChoice({ source: 'manual', credentialId: '', credentialName: '' });
          }}
        />
      </div>
      {source === 'vault' ? (
        <div>
          <div className="mb-1 text-sm text-[var(--color-text-2)]">{label || t('tool.credential.label', '凭据')}</div>
          <CredentialPicker
            category={picker.category}
            type={picker.type}
            value={credentialId || undefined}
            showVaultLink={false}
            placeholder={t('tool.credential.required', '请选择凭据')}
            emptyText={t('tool.credential.empty', '暂无凭据')}
            boundOption={
              credentialId
                ? { credentialId, name: boundName, unavailable: true }
                : undefined
            }
            onNamesResolved={visible.onNamesResolved}
            onChange={(next) => {
              if (!next) {
                onChoice({ source: 'vault', credentialId: '', credentialName: '' });
                return;
              }
              onChoice({
                source: 'vault',
                credentialId: next,
                credentialName: visible.names.get(next) || credentialName,
              });
            }}
          />
          <div className="mt-1 text-[12px] leading-[18px] text-[var(--color-text-3)]">
            {t('tool.credential.vaultHint', '密码由凭据库管理')}
          </div>
        </div>
      ) : null}
      {unavailable ? (
        <Alert
          type="warning"
          showIcon
          message={t(
            'tool.credential.unusable',
            '当前组织不可使用已绑定的凭据，请另选凭据或改回手填并重新填写',
          )}
        />
      ) : null}
    </div>
  );
}

export function useConnectionTargetLock(instanceId: string | null) {
  const [flags, setFlags] = useState<Record<string, boolean>>({});
  const report = (slot: 'account' | 'certificate', locked: boolean) => {
    if (!instanceId) return;
    const key = `${instanceId}:${slot}`;
    setFlags((current) => (current[key] === locked ? current : { ...current, [key]: locked }));
  };
  const locked = Boolean(
    instanceId && (flags[`${instanceId}:account`] || flags[`${instanceId}:certificate`]),
  );
  return { locked, report };
}

function AccountModeSwitch({
  tool,
  mode,
  onMode,
}: {
  tool: 'redis' | 'elasticsearch';
  mode: AccountMode;
  onMode: (mode: AccountMode) => void;
}) {
  const { t } = useTranslation();
  const options = tool === 'redis'
    ? [
      { label: t('tool.credential.passwordOnly', '密码'), value: 'token' },
      { label: t('tool.credential.usernamePassword', '用户名和密码'), value: 'sql' },
    ]
    : [
      { label: t('tool.credential.usernamePassword', '用户名和密码'), value: 'sql' },
      { label: t('tool.credential.apiKey', 'API Key'), value: 'token' },
    ];
  return (
    <div>
      <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.credential.accountMode', '账号方式')}</div>
      <Radio.Group
        value={mode}
        optionType="button"
        options={options}
        onChange={(event) => onMode(event.target.value)}
      />
    </div>
  );
}

export function ConnectionAccountFields({
  tool,
  accountMode,
  apiKeyMode,
  source,
  credentialId,
  credentialName,
  onChoice,
  onMode,
  onUnavailable,
  children,
}: {
  tool: ConnectionTool;
  accountMode?: AccountMode;
  apiKeyMode?: boolean;
  source: CredentialSource;
  credentialId: string;
  credentialName: string;
  onChoice: (choice: AccountSlot) => void;
  onMode?: (mode: AccountMode) => void;
  onUnavailable?: (locked: boolean) => void;
  children?: React.ReactNode;
}) {
  const picker = accountPicker(tool, { accountMode, apiKeyMode });
  const modeTool = tool === 'redis' || tool === 'elasticsearch' ? tool : null;
  const mode: AccountMode = tool === 'elasticsearch'
    ? (apiKeyMode ? 'token' : 'sql')
    : (accountMode === 'sql' ? 'sql' : 'token');
  return (
    <div className="space-y-4">
      {modeTool && onMode ? (
        <AccountModeSwitch
          tool={modeTool}
          mode={mode}
          onMode={(next) => {
            if (next !== mode) onMode(next);
          }}
        />
      ) : null}
      <ToolCredentialPicker
        picker={picker}
        source={source}
        credentialId={credentialId}
        credentialName={credentialName}
        onChoice={onChoice}
        onUnavailable={onUnavailable}
      />
      {source === 'manual' ? children : null}
    </div>
  );
}

export function ConnectionCertificateFields({
  tool,
  source,
  credentialId,
  credentialName,
  onChoice,
  onUnavailable,
  children,
}: {
  tool: ConnectionTool;
  source: CredentialSource;
  credentialId: string;
  credentialName: string;
  onChoice: (choice: AccountSlot) => void;
  onUnavailable?: (locked: boolean) => void;
  children?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const picker = certificatePicker(tool);
  if (!picker) return null;
  return (
    <div className="space-y-4">
      <ToolCredentialPicker
        label={t('tool.credential.certificate', '证书')}
        sourceLabel={t('tool.credential.certificateSource', '证书来源')}
        picker={picker}
        source={source}
        credentialId={credentialId}
        credentialName={credentialName}
        onChoice={onChoice}
        onUnavailable={onUnavailable}
      />
      {source === 'manual' ? children : null}
    </div>
  );
}

export function McpAuthTokenField({
  value,
  onChange,
}: {
  value?: string;
  onChange?: (value: string) => void;
}) {
  const { t } = useTranslation();
  const form = Form.useFormInstance();
  const source = Form.useWatch('credential_source', form) === 'vault' ? 'vault' : 'manual';
  const credentialId = String(Form.useWatch('credential_id', form) || '');
  const credentialName = String(Form.useWatch('credential_name', form) || '');
  return (
    <div className="space-y-3">
      <ToolCredentialPicker
        picker={mcpAuthTokenPicker()}
        source={source}
        credentialId={credentialId}
        credentialName={credentialName}
        onChoice={(choice) => {
          form.setFieldsValue({
            credential_source: choice.source,
            credential_id: choice.source === 'vault' ? choice.credentialId : undefined,
            credential_name: choice.source === 'vault' ? choice.credentialName : undefined,
          });
          if (choice.source === 'vault') onChange?.('');
        }}
      />
      {source === 'manual' ? (
        <Input.Password
          value={value}
          placeholder={`${t('common.inputMsg')}Token`}
          onChange={(event) => onChange?.(event.target.value)}
        />
      ) : null}
    </div>
  );
}
