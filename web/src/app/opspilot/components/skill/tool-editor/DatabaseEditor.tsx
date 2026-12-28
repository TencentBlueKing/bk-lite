import React, { forwardRef } from 'react';
import { Input, InputNumber, Switch, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useSkillApi } from '@/app/opspilot/api/skill';
import { accountChoicePatch, certificateChoicePatch, incompleteVaultSlot } from '@/app/opspilot/utils/toolCredentialSlots';
import { ConnectionAccountFields, ConnectionCertificateFields } from '../toolCredentialPicker';
import { InstanceEditor, type EditorHandle, type EditorProps, type Fields } from './InstanceEditor';
import type { Database, DatabaseInstance } from '@/app/opspilot/utils/toolConnections/databaseTools';
import { serializeInstances } from '@/app/opspilot/utils/toolConnections/instances';

type ConnectionTest<D extends Database> =
  (record: Omit<ReturnType<D['create']>, 'testStatus'>) => Promise<void>;

export function databaseEditor<D extends Database>(
  driver: D,
  getTest: (api: ReturnType<typeof useSkillApi>) => ConnectionTest<D>,
) {
  const { tool, port, prefix, create, parse } = driver;
  const Editor = forwardRef<EditorHandle, EditorProps>(({ initialKwargs, onSave }, ref) => {
    const { t } = useTranslation();
    const test = getTest(useSkillApi());

    function submit(rows: DatabaseInstance[]) {
      if (rows.some((row) => !row.host.trim())) {
        message.error(t(`tool.${tool}.hostRequired`));
        return false;
      }
      // MySQL 关闭 SSL 时保留草稿，但不要求填写 TLS 凭据。
      const missing = rows.some((row) => incompleteVaultSlot(tool, 'ssl' in row && !row.ssl
        ? { ...row, tls_credential_source: 'manual', tls_credential_id: '' }
        : row));
      if (missing) {
        message.error(t('tool.credential.required', '请选择凭据'));
        return false;
      }
      const trimmed = rows.map((row) => ({ ...row, name: row.name.trim(), host: row.host.trim() }));
      onSave(serializeInstances(tool, trimmed));
      return true;
    }

    return (
      <InstanceEditor<DatabaseInstance>
        editorRef={ref}
        tool={tool}
        read={() => parse(initialKwargs)}
        prefix={prefix}
        create={create}
        describe={(row) => row.host ? `${row.host}:${row.port}` : ''}
        submit={submit}
        test={test as ConnectionTest<Database>}
      >
        {fields => <DatabaseFields {...fields} tool={tool} port={port} />}
      </InstanceEditor>
    );
  });
  Editor.displayName = `${tool[0].toUpperCase()}${tool.slice(1)}ToolEditor`;
  return Editor;
}

function DatabaseFields({
  tool, port, row, change, patch, locked, report,
}: Fields<DatabaseInstance> & Pick<Database, 'tool' | 'port'>) {
  const { t } = useTranslation();
  const label = (key: string) => t(`tool.${tool}.${key}`);
  return (
    <>
      <div className="grid grid-cols-2 gap-4">
        <div>
          <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('host')}</div>
          <Input disabled={locked} value={row.host} onChange={(e) => change('host', e.target.value)} placeholder={label('hostPlaceholder')} />
        </div>
        <div>
          <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('port')}</div>
          <InputNumber disabled={locked} style={{ width: '100%' }} value={row.port} min={1} max={65535}
            onChange={(v) => change('port', v ?? port)} placeholder={String(port)} />
        </div>
      </div>
      {'service_name' in row ? (
        <div>
          <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('serviceName')}</div>
          <Input disabled={locked} value={row.service_name} onChange={(e) => patch({ service_name: e.target.value })} placeholder={label('serviceNamePlaceholder')} />
        </div>
      ) : (
        <div>
          <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('database')}</div>
          <Input disabled={locked} value={row.database} onChange={(e) => patch({ database: e.target.value })}
            placeholder={tool === 'mysql' ? label('databasePlaceholder') : tool === 'postgres' ? 'postgres' : 'master'} />
        </div>
      )}
      <ConnectionAccountFields
        tool={tool}
        source={row.credential_source}
        credentialId={row.credential_id}
        credentialName={row.credential_name}
        onChoice={(choice) => patch(accountChoicePatch(tool, choice))}
        onUnavailable={(value) => report('account', value)}
      >
        <div className="grid grid-cols-2 gap-4">
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('user')}</div>
            <Input value={row.user} onChange={(e) => change('user', e.target.value)} placeholder={label('userPlaceholder')} />
          </div>
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('password')}</div>
            <Input.Password value={row.password} onChange={(e) => change('password', e.target.value)} placeholder={label('passwordPlaceholder')} />
          </div>
        </div>
      </ConnectionAccountFields>
      {'nls_lang' in row && (
        <div>
          <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('nlsLang')}</div>
          <Input value={row.nls_lang} onChange={(e) => patch({ nls_lang: e.target.value })} placeholder="AMERICAN_AMERICA.AL32UTF8" />
        </div>
      )}
      {'ssl' in row && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('charset')}</div>
              <Input value={row.charset} onChange={(e) => patch({ charset: e.target.value })} placeholder="utf8mb4" />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{label('collation')}</div>
              <Input value={row.collation} onChange={(e) => patch({ collation: e.target.value })} placeholder="utf8mb4_unicode_ci" />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Switch checked={row.ssl} onChange={(ssl) => patch({ ssl })} />
            <span>{label('ssl')}</span>
          </div>
          {row.ssl && (
            <ConnectionCertificateFields
              tool="mysql"
              source={row.tls_credential_source}
              credentialId={row.tls_credential_id}
              credentialName={row.tls_credential_name}
              onChoice={(choice) => patch(certificateChoicePatch('mysql', choice))}
              onUnavailable={(value) => report('certificate', value)}
            >
              {([['ssl_ca', 'sslCa'], ['ssl_cert', 'sslCert'], ['ssl_key', 'sslKey']] as const).map(([field, key]) => (
                <div key={field}>
                  <div className="mb-1 text-sm text-[var(--color-text-2)]">{label(key)}</div>
                  <Input value={row[field]} onChange={(e) => patch({ [field]: e.target.value })} placeholder={label(`${key}Placeholder`)} />
                </div>
              ))}
            </ConnectionCertificateFields>
          )}
        </>
      )}
    </>
  );
}
