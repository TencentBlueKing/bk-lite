import React from 'react';
import { Alert, Input, Select, Switch } from 'antd';
import { PASSWORD_PLACEHOLDER, SNMP_INTEGRITY_OPTIONS, SNMP_PRIVACY_OPTIONS } from '@/app/cmdb/constants/professCollection';
import { InputRow, SecretInput, renderPort, renderSecretField, renderTextField, type CredentialFieldProps } from './credentialFieldControls';
import styles from '../index.module.scss';

export function renderNetworkCredentialFields(fields: CredentialFieldProps): React.ReactNode | null {
  const { item, index, shape, editMode, t, updateItem } = fields;

  if (shape === 'snmp') {
    const version = item.version || 'v2';
    const level = item.level || 'authNoPriv';
    return (
      <div className={styles.credentialFieldGrid}>
        <InputRow label={t('Collection.SNMPTask.version', '版本')}>
          <Select value={version} onChange={(nextValue) => updateItem(index, { version: nextValue })}>
            <Select.Option value="v2">V2</Select.Option>
            <Select.Option value="v2c">V2C</Select.Option>
            <Select.Option value="v3">V3</Select.Option>
          </Select>
        </InputRow>
        {renderPort(fields)}

        {version !== 'v3' ? (
          <InputRow label={t('Collection.SNMPTask.communityString', '团体字')}>
            <SecretInput
              value={item.community}
              placeholder={t('common.inputTip', '请输入')}
              editMode={editMode}
              onChange={(nextValue) => updateItem(index, { community: nextValue })}
            />
          </InputRow>
        ) : (
          <>
            <InputRow label={t('Collection.SNMPTask.securityLevel', '安全级别')}>
              <Select value={level} onChange={(nextValue) => updateItem(index, { level: nextValue })}>
                <Select.Option value="authNoPriv">{t('Collection.SNMPTask.authNoPriv', '认证不加密')}</Select.Option>
                <Select.Option value="authPriv">{t('Collection.SNMPTask.authPriv', '认证加密')}</Select.Option>
              </Select>
            </InputRow>
            {renderTextField(fields, 'username', t('Collection.SNMPTask.userName', '用户'), { placeholder: t('common.inputTip', '请输入') })}
            {renderSecretField(fields, 'authkey', t('Collection.SNMPTask.authPassword', '认证密码'))}
            <InputRow label={t('Collection.SNMPTask.hashAlgorithm', '哈希算法')}>
              <Select
                value={item.integrity || 'sha'}
                options={[...SNMP_INTEGRITY_OPTIONS]}
                onChange={(nextValue) => updateItem(index, { integrity: nextValue })}
              />
            </InputRow>
            {level === 'authPriv' && (
              <>
                <InputRow label={t('Collection.SNMPTask.encryptAlgorithm', '加密算法')}>
                  <Select
                    value={item.privacy || 'aes'}
                    options={[...SNMP_PRIVACY_OPTIONS]}
                    onChange={(nextValue) => updateItem(index, { privacy: nextValue })}
                  />
                </InputRow>
                {renderSecretField(fields, 'privkey', t('Collection.SNMPTask.encryptKey', '加密密钥'))}
              </>
            )}
          </>
        )}
      </div>
    );
  }

  if (shape === 'winrm') {
    const scheme = item.scheme || 'https';
    return (
      <div className={styles.credentialFieldGrid}>
        {renderTextField(fields, 'username', t('user', '用户'), { placeholder: t('Collection.PCTask.usernameTip', '支持域、本地和 UPN 表达') })}
        {renderSecretField(fields, 'password', t('password', '密码'))}
        <InputRow label={t('Collection.PCTask.scheme', '协议')}>
          <Select
            value={scheme}
            onChange={(nextValue) =>
              updateItem(index, {
                scheme: nextValue,
                port: nextValue === 'https' ? 5986 : 5985,
              })
            }
            options={[
              { label: 'HTTPS', value: 'https' },
              { label: 'HTTP', value: 'http' },
            ]}
          />
        </InputRow>
        {renderPort(fields)}
        <InputRow label={t('Collection.PCTask.transport', '认证方式')} required={false}>
          <Input value="NTLM" disabled />
        </InputRow>
        <InputRow label={t('Collection.PCTask.certValidation', '证书校验')} required={false}>
          <Switch
            checked={Boolean(item.certValidation)}
            onChange={(checked) => updateItem(index, { certValidation: checked })}
          />
        </InputRow>
        {(scheme === 'http' || !item.certValidation) && (
          <Alert
            type="warning"
            showIcon
            message={
              scheme === 'http'
                ? t('Collection.PCTask.winrmHttpWarning', 'HTTP 明文传输凭据，仅建议在受信网络使用')
                : t('Collection.PCTask.winrmCertWarning', '关闭证书校验存在中间人攻击风险')
            }
          />
        )}
      </div>
    );
  }

  if (shape === 'macos_ssh') {
    const authType = item.authType || 'password';
    return (
      <div className={styles.credentialFieldGrid}>
        {renderTextField(fields, 'username', t('user', '用户'), { placeholder: t('common.inputTip', '请输入') })}
        {renderPort(fields)}
        <InputRow label={t('Collection.PCTask.authType', '认证方式')}>
          <Select
            value={authType}
            onChange={(nextValue) =>
              updateItem(
                index,
                nextValue === 'privateKey'
                  ? { authType: nextValue, password: '' }
                  : { authType: nextValue, private_key: '', passphrase: '' }
              )
            }
            options={[
              { label: t('Collection.PCTask.authTypePassword', '密码'), value: 'password' },
              { label: t('Collection.PCTask.authTypePrivateKey', 'PEM 私钥'), value: 'privateKey' },
            ]}
          />
        </InputRow>
        {authType === 'privateKey' ? (
          <>
            <InputRow label={t('Collection.PCTask.privateKey', '私钥')}>
              <Input.TextArea
                rows={4}
                value={item.private_key === PASSWORD_PLACEHOLDER ? '' : item.private_key}
                placeholder={t('Collection.PCTask.privateKeyTip', '粘贴 PEM 格式私钥')}
                onChange={(event) => updateItem(index, { private_key: event.target.value })}
              />
            </InputRow>
            {renderSecretField(fields, 'passphrase', t('Collection.PCTask.passphrase', '密码短语'), {
              required: false,
              placeholder: t('Collection.PCTask.passphraseTip', '私钥有密码短语时填写'),
            })}
          </>
        ) : (
          renderSecretField(fields, 'password', t('password', '密码'))
        )}
      </div>
    );
  }

  return null;
}
