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
import { elasticsearch } from '@/app/opspilot/utils/toolConnections/services';

export type ElasticsearchInstanceFormValue = ReturnType<typeof elasticsearch.create>;
export type ElasticsearchTestStatus = ElasticsearchInstanceFormValue['testStatus'];
export const parseEsToolConfig = elasticsearch.parse;
export type ElasticsearchToolEditorHandle = EditorHandle;

const ElasticsearchToolEditor = forwardRef<EditorHandle, EditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { testEsConnection } = useSkillApi();

  const submit = (instances: ElasticsearchInstanceFormValue[]) => {
    if (instances.some((inst) => !inst.url.trim())) { message.error(t('tool.elasticsearch.urlRequired')); return false; }
    if (instances.some((inst) => incompleteVaultSlot('elasticsearch', inst))) {
      message.error(t('tool.credential.required', '请选择凭据'));
      return false;
    }
    const trimmed = instances.map((inst) => ({ ...inst, name: inst.name.trim(), url: inst.url.trim() }));
    onSave(serializeInstances('elasticsearch', trimmed, 'es'));
    return true;
  };

  return (
    <InstanceEditor<ElasticsearchInstanceFormValue>
      editorRef={ref}
      tool="elasticsearch"
      prefix={elasticsearch.prefix}
      read={() => parseEsToolConfig(initialKwargs)}
      create={elasticsearch.create}
      describe={(row) => row.url}
      submit={submit}
      test={testEsConnection}
    >
      {({ row, change, patch, locked, report }) => (
        <>
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.url')}</div>
            <Input disabled={locked} value={row.url} onChange={(e) => change('url', e.target.value)} placeholder="http://127.0.0.1:9200" />
          </div>
          <ConnectionAccountFields
            tool="elasticsearch"
            apiKeyMode={row.api_key_mode}
            source={row.credential_source}
            credentialId={row.credential_id}
            credentialName={row.credential_name}
            onMode={(mode) => patch(accountModePatch('elasticsearch', mode))}
            onChoice={(choice) => patch(accountChoicePatch('elasticsearch', choice))}
            onUnavailable={(value) => report('account', value)}
          >
            {row.api_key_mode ? (
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.apiKey')}</div>
                <Input.Password value={row.api_key} onChange={(e) => change('api_key', e.target.value)} placeholder={t('tool.elasticsearch.apiKeyPlaceholder')} />
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.username')}</div>
                  <Input value={row.username} onChange={(e) => change('username', e.target.value)} placeholder={t('tool.elasticsearch.usernamePlaceholder')} />
                </div>
                <div>
                  <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.password')}</div>
                  <Input.Password value={row.password} onChange={(e) => change('password', e.target.value)} placeholder={t('tool.elasticsearch.passwordPlaceholder')} />
                </div>
              </div>
            )}
          </ConnectionAccountFields>
          <ConnectionCertificateFields
            tool="elasticsearch"
            source={row.tls_credential_source}
            credentialId={row.tls_credential_id}
            credentialName={row.tls_credential_name}
            onChoice={(choice) => patch(certificateChoicePatch('elasticsearch', choice))}
            onUnavailable={(value) => report('certificate', value)}
          >
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.caCerts')}</div>
              <Input.TextArea value={row.ca_certs} onChange={(e) => change('ca_certs', e.target.value)} placeholder={t('tool.elasticsearch.caCertsPlaceholder')} rows={3} className="font-mono text-xs" />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.clientCert')}</div>
              <Input.TextArea value={row.client_cert} onChange={(e) => change('client_cert', e.target.value)} placeholder={t('tool.elasticsearch.clientCertPlaceholder')} rows={3} className="font-mono text-xs" />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.clientKey')}</div>
              <Input.TextArea value={row.client_key} onChange={(e) => change('client_key', e.target.value)} placeholder={t('tool.elasticsearch.clientKeyPlaceholder')} rows={3} className="font-mono text-xs" />
            </div>
          </ConnectionCertificateFields>
          <div className="flex items-center gap-3">
            <div className="text-sm text-[var(--color-text-2)]">{t('tool.elasticsearch.verifyCerts')}</div>
            <Switch checked={row.verify_certs} onChange={(v) => change('verify_certs', v)} />
          </div>
        </>
      )}
    </InstanceEditor>
  );
});

ElasticsearchToolEditor.displayName = 'ElasticsearchToolEditor';
export default ElasticsearchToolEditor;
