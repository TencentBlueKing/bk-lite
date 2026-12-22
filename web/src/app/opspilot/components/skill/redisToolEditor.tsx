'use client';

import React, { forwardRef } from 'react';
import { Input, Switch, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useSkillApi } from '@/app/opspilot/api/skill';
import {
  accountChoicePatch,
  accountModePatch,
  certificateChoicePatch,
  incompleteVaultSlot,
} from '@/app/opspilot/utils/toolCredentialSlots';
import {
  ConnectionAccountFields,
  ConnectionCertificateFields,
} from './toolCredentialPicker';
import { InstanceEditor, type EditorProps, type EditorHandle } from './tool-editor/InstanceEditor';
import { serializeInstances } from '@/app/opspilot/utils/toolConnections/instances';
import { redis } from '@/app/opspilot/utils/toolConnections/services';

export type RedisInstanceFormValue = ReturnType<typeof redis.create>;
export type RedisTestStatus = RedisInstanceFormValue['testStatus'];
export const parseRedisToolConfig = redis.parse;
export type RedisToolEditorHandle = EditorHandle;

const RedisToolEditor = forwardRef<EditorHandle, EditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { testRedisConnection } = useSkillApi();

  const submit = (instances: RedisInstanceFormValue[]) => {
    if (instances.some((inst) => !inst.url.trim())) { message.error(t('tool.redis.urlRequired')); return false; }
    if (instances.some((inst) => incompleteVaultSlot('redis', inst))) {
      message.error(t('tool.credential.required', '请选择凭据'));
      return false;
    }
    const trimmed = instances.map((inst) => ({ ...inst, name: inst.name.trim(), url: inst.url.trim() }));
    onSave(serializeInstances('redis', trimmed));
    return true;
  };

  return (
    <InstanceEditor<RedisInstanceFormValue>
      editorRef={ref}
      tool="redis"
      prefix={redis.prefix}
      read={() => parseRedisToolConfig(initialKwargs)}
      create={redis.create}
      describe={(row) => row.url}
      submit={submit}
      test={testRedisConnection}
    >
      {({ row, change, patch, locked, report }) => (
        <>
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.url')}</div>
            <Input
              disabled={locked}
              value={row.url}
              onChange={(e) => change('url', e.target.value)}
              placeholder={t('tool.redis.urlPlaceholder')}
            />
          </div>

          <ConnectionAccountFields
            tool="redis"
            accountMode={row.account_mode}
            source={row.credential_source}
            credentialId={row.credential_id}
            credentialName={row.credential_name}
            onMode={(mode) => patch(accountModePatch('redis', mode))}
            onChoice={(choice) => patch(accountChoicePatch('redis', choice))}
            onUnavailable={(value) => report('account', value)}
          >
            <div className="grid grid-cols-2 gap-4">
              {row.account_mode === 'sql' ? (
                <div>
                  <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.username')}</div>
                  <Input
                    value={row.username}
                    onChange={(e) => change('username', e.target.value)}
                    placeholder={t('tool.redis.usernamePlaceholder')}
                  />
                </div>
              ) : null}
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.password')}</div>
                <Input.Password
                  value={row.password}
                  onChange={(e) => change('password', e.target.value)}
                  placeholder={t('tool.redis.passwordPlaceholder')}
                />
              </div>
            </div>
          </ConnectionAccountFields>

          <div className="grid grid-cols-2 gap-4">
            <div className="flex items-center gap-2">
              <Switch checked={row.ssl} onChange={(checked) => change('ssl', checked)} />
              <span>{t('tool.redis.ssl')}</span>
            </div>
            <div className="flex items-center gap-2">
              <Switch checked={row.cluster_mode} onChange={(checked) => change('cluster_mode', checked)} />
              <span>{t('tool.redis.clusterMode')}</span>
            </div>
          </div>

          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCaPath')}</div>
            <Input
              value={row.ssl_ca_path}
              onChange={(e) => change('ssl_ca_path', e.target.value)}
              placeholder={t('tool.redis.sslCaPathPlaceholder')}
            />
          </div>

          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCertReqs')}</div>
            <Input
              value={row.ssl_cert_reqs}
              onChange={(e) => change('ssl_cert_reqs', e.target.value)}
              placeholder={t('tool.redis.sslCertReqsPlaceholder')}
            />
          </div>

          <ConnectionCertificateFields
            tool="redis"
            source={row.tls_credential_source}
            credentialId={row.tls_credential_id}
            credentialName={row.tls_credential_name}
            onChoice={(choice) => patch(certificateChoicePatch('redis', choice))}
            onUnavailable={(value) => report('certificate', value)}
          >
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCaCerts')}</div>
              <Input
                value={row.ssl_ca_certs}
                onChange={(e) => change('ssl_ca_certs', e.target.value)}
                placeholder={t('tool.redis.sslCaCertsPlaceholder')}
              />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCertfile')}</div>
              <Input
                value={row.ssl_certfile}
                onChange={(e) => change('ssl_certfile', e.target.value)}
                placeholder={t('tool.redis.sslCertfilePlaceholder')}
              />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslKeyfile')}</div>
              <Input
                value={row.ssl_keyfile}
                onChange={(e) => change('ssl_keyfile', e.target.value)}
                placeholder={t('tool.redis.sslKeyfilePlaceholder')}
              />
            </div>
          </ConnectionCertificateFields>
        </>
      )}
    </InstanceEditor>
  );
});

RedisToolEditor.displayName = 'RedisToolEditor';
export default RedisToolEditor;
