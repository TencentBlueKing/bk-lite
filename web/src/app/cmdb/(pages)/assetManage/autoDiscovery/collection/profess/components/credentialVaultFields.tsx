import React from 'react';
import { Input, Select, Switch } from 'antd';
import { isVaultAuthField } from '../utils/vaultAuthFields';
import { IPMI_PRIVILEGE_OPTIONS, InputRow, renderCloudLocation, renderNetworkTransport, renderPort, renderServiceAccount, renderTls, type CredentialFieldProps } from './credentialFieldControls';
import styles from '../index.module.scss';

const VAULT_META_KEYS = new Set([
  'credential_id', 'credential_version', 'credential_source',
  'vault_credential_id', 'vault_actor_context', '_client_id',
  'vault_type_key',
]);

export function renderVaultDynamicFields(fields: CredentialFieldProps) {
  const { item, index, shape, updateItem, t, showPort, collectModelId } = fields;
  const known = new Set([
    'port', 'snmp_port', 'https_port', 'database', 'scheme', 'verify_tls',
    'transport_protocol', 'privilege', 'ssl', 'regionId', 'regionName',
    'source', 'user_type', 'subscription_id', 'enable_password', 'project_id',
    'projectId', 'service_username', 'service_password', 'auth_source',
  ]);
  const extras = Object.entries(item).filter(([key, value]) =>
    !VAULT_META_KEYS.has(key) && !isVaultAuthField(key, item) && !known.has(key)
    && value !== undefined && (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean')
  );
  return (
    <div className={styles.credentialFieldGrid}>
      {(shape === 'network_config_file' || item.transport_protocol !== undefined) && renderNetworkTransport(fields)}
      {shape !== 'cloud' && (showPort || shape === 'snmp' || shape === 'winsphere') && renderPort(fields)}
      {renderServiceAccount(fields)}
      {shape === 'cloud' && renderCloudLocation(fields)}
      {collectModelId === 'smartx' && (
        <InputRow label={t('Collection.smartxTask.source', '认证来源')}>
          <Input value={item.source || 'LOCAL'} onChange={(event) => updateItem(index, { source: event.target.value })} />
        </InputRow>
      )}
      {collectModelId === 'fusioncompute' && (
        <InputRow label={t('Collection.fusioncomputeTask.userType', '用户类型')}>
          <Input value={item.user_type ?? '0'} onChange={(event) => updateItem(index, { user_type: event.target.value })} />
        </InputRow>
      )}
      {collectModelId === 'azure' && (
        <InputRow label={t('Collection.azureTask.subscriptionId', '订阅 ID')}>
          <Input value={item.subscription_id} onChange={(event) => updateItem(index, { subscription_id: event.target.value })} />
        </InputRow>
      )}
      {collectModelId === 'openstack' && (
        <InputRow label={t('Collection.platformApiTask.projectId', '项目 ID')} required={false}>
          <Input value={item.project_id} onChange={(event) => updateItem(index, { project_id: event.target.value })} />
        </InputRow>
      )}
      {(shape === 'sql' && item.database !== undefined) && (
        <InputRow label={t('Collection.database', '数据库')}>
          <Input value={item.database} onChange={(event) => updateItem(index, { database: event.target.value })} />
        </InputRow>
      )}
      {(shape === 'influxdb' || item.scheme !== undefined) && (
        <InputRow label={t('Collection.influxdbTask.scheme', '连接协议')}>
          <Select value={item.scheme || 'http'} options={['http', 'https'].map((value) => ({ label: value.toUpperCase(), value }))}
            onChange={(scheme) => updateItem(index, { scheme })} />
        </InputRow>
      )}
      {shape === 'network_config_file' && item.vault_type_key !== 'network_cli' && (
        <InputRow label={t('Collection.credentialPool.enablePassword', '特权密码')} required={false}>
          <Input.Password value={item.enable_password} autoComplete="new-password"
            onChange={(event) => updateItem(index, { enable_password: event.target.value })} />
        </InputRow>
      )}
      {item.privilege !== undefined && (
        <InputRow label={t('Collection.IPMITask.privilege', '权限级别')}>
          <Select value={item.privilege} options={IPMI_PRIVILEGE_OPTIONS}
            onChange={(privilege) => updateItem(index, { privilege })} />
        </InputRow>
      )}
      {item.verify_tls !== undefined && renderTls(fields)}
      {item.ssl !== undefined && (
        <InputRow label={t('Collection.VMTask.sslVerify', 'SSL 验证')}>
          <Switch checked={Boolean(item.ssl)} onChange={(ssl) => updateItem(index, { ssl })} />
        </InputRow>
      )}
      {extras.map(([key, value]) => (
        <InputRow key={key} label={t(`Collection.${key}`, key)}>
          {typeof value === 'boolean'
            ? <Switch checked={value} onChange={(next) => updateItem(index, { [key]: next })} />
            : <Input disabled={collectModelId === 'manageone' && key === 'api_version'} value={value} onChange={(event) => updateItem(index, { [key]: event.target.value })} />}
        </InputRow>
      ))}
    </div>
  );
}
