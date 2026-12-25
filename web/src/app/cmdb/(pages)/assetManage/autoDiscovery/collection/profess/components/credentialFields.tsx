import React from 'react';
import { Alert, Input, Select, Switch } from 'antd';
import { IPMI_PRIVILEGE_OPTIONS, InputRow, renderNetworkTransport, renderPort, renderSecretField, renderServiceAccount, renderTextField, renderTls, type CredentialFieldProps } from './credentialFieldControls';
import { renderVaultDynamicFields } from './credentialVaultFields';
import { renderNetworkCredentialFields } from './credentialNetworkFields';
import { renderPlatformCredentialFields } from './credentialPlatformFields';
import styles from '../index.module.scss';

export { normalizeNetworkTransport } from './credentialFieldControls';
export type { CredentialShape } from './credentialFieldControls';

export default function CredentialFields(fields: CredentialFieldProps) {
  if (fields.vault) return renderVaultDynamicFields(fields);
  const network = renderNetworkCredentialFields(fields);
  if (network !== null) return network;
  const platform = renderPlatformCredentialFields(fields);
  if (platform !== null) return platform;
  const { item, index, shape, showDatabase, showPort, t, updateItem } = fields;

  const useVMLabels = shape === 'sql' || shape === 'vm';
  return (
    <div className={styles.credentialFieldGrid}>
      {shape === 'network_config_file' && renderNetworkTransport(fields)}
      {renderTextField(
        fields, shape === 'sql' ? 'user' : 'username',
        useVMLabels ? t('Collection.VMTask.username', '用户') : t('user', '用户'),
        { placeholder: t('common.inputTip', '请输入') },
      )}
      {renderSecretField(fields, 'password', useVMLabels ? t('Collection.VMTask.password', '密码') : t('password', '密码'))}
      {showPort && renderPort(fields)}
      {shape === 'redfish' && (
        <>
          {renderTls(fields, t('Collection.RedfishTask.verifyTls', '校验证书'))}
          {item.verify_tls === false && (
            <Alert
              type="warning"
              showIcon
              message={t(
                'Collection.RedfishTask.tlsWarning',
                '关闭证书校验会增加中间人攻击风险，仅应临时用于受信任网络中的自签名证书。',
              )}
            />
          )}
        </>
      )}
      {shape === 'sql' && ['namespace', 'bucket'].filter((key) => item[key] !== undefined).map((key) => (
        <InputRow key={key} label={t(`Collection.${key}`, key)}>
          <Input value={String(item[key] ?? '')} onChange={(event) => updateItem(index, { [key]: event.target.value })} />
        </InputRow>
      ))}
      {shape === 'sql' && showDatabase && (
        renderTextField(fields, 'database', t('Collection.database', '数据库'), { placeholder: t('common.inputTip', '请输入') })
      )}
      {shape === 'vm' && (
        <InputRow label={t('Collection.VMTask.sslVerify', 'SSL 验证')}>
          <Switch
            checked={Boolean(item.ssl)}
            onChange={(checked) => updateItem(index, { ssl: checked })}
          />
        </InputRow>
      )}
      {renderServiceAccount(fields)}
      {shape === 'network_config_file' && (
        renderSecretField(fields, 'enable_password', t('Collection.credentialPool.enablePassword', '特权密码'), { required: false })
      )}
      {shape === 'ipmi' && (
        <InputRow label={t('Collection.IPMITask.privilege', '权限级别')}>
          <Select
            value={item.privilege || 'administrator'}
            onChange={(nextValue) => updateItem(index, { privilege: nextValue })}
            options={IPMI_PRIVILEGE_OPTIONS}
            placeholder={t('common.selectTip', '请选择')}
          />
        </InputRow>
      )}
    </div>
  );
}
