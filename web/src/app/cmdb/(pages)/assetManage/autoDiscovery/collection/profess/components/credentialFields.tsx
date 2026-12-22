import React from 'react';
import { Alert, Button, Input, InputNumber, Select, Switch, Tooltip } from 'antd';
import { QuestionCircleOutlined, SyncOutlined } from '@ant-design/icons';
import {
  PASSWORD_PLACEHOLDER,
  SNMP_INTEGRITY_OPTIONS,
  SNMP_PRIVACY_OPTIONS,
} from '@/app/cmdb/constants/professCollection';
import type { CredentialPoolItem, CredentialSchema } from '@/app/cmdb/types/autoDiscovery';
import { isVaultAuthField } from '../utils/vaultAuthFields';
import styles from '../index.module.scss';

export type CredentialShape = 'ssh' | 'sql' | 'snmp' | 'config_file' | 'network_config_file' | 'vm' | 'winsphere' | 'cloud' | 'ipmi' | 'redfish' | 'winrm' | 'macos_ssh' | 'influxdb' | 'platform_api';

interface CredentialFieldProps {
  vault: boolean;
  collectModelId?: string;
  item: CredentialPoolItem;
  index: number;
  shape: CredentialShape;
  editMode: boolean;
  showDatabase: boolean;
  showPort: boolean;
  cloudRegionOptions: { label: string; value: string }[];
  cloudRegionLoading: boolean;
  onCloudRegionRefresh?: () => void;
  onCredentialFieldChange?: (field: string) => void;
  cloudCredentialLabels?: {
    accessKey: string;
    accessSecret: string;
    projectId?: string;
  };
  credentialSchema?: CredentialSchema;
  t: (key: string, defaultMessage?: string) => string;
  updateItem: (index: number, patch: Partial<CredentialPoolItem>) => void;
}

const IPMI_PRIVILEGE_OPTIONS = [
  { label: 'callback', value: 'callback' },
  { label: 'user', value: 'user' },
  { label: 'operator', value: 'operator' },
  { label: 'administrator', value: 'administrator' },
];

const NETWORK_SSH_DEFAULT_PORT = 22;
const NETWORK_TELNET_DEFAULT_PORT = 23;

export function normalizeNetworkTransport(value?: string): 'ssh' | 'telnet' {
  return String(value || 'ssh').trim().toLowerCase() === 'telnet' ? 'telnet' : 'ssh';
}

function defaultPortForNetworkTransport(protocol: 'ssh' | 'telnet'): number {
  return protocol === 'telnet' ? NETWORK_TELNET_DEFAULT_PORT : NETWORK_SSH_DEFAULT_PORT;
}

function portForNetworkTransportSwitch(currentPort: unknown, nextProtocol: 'ssh' | 'telnet'): number {
  const numeric = Number(currentPort);
  const previousDefault = nextProtocol === 'telnet' ? NETWORK_SSH_DEFAULT_PORT : NETWORK_TELNET_DEFAULT_PORT;
  if (currentPort === undefined || currentPort === null || currentPort === '' || numeric === previousDefault) {
    return defaultPortForNetworkTransport(nextProtocol);
  }
  return Number.isFinite(numeric) ? numeric : defaultPortForNetworkTransport(nextProtocol);
}

function SecretInput({
  id,
  value,
  placeholder,
  editMode,
  onChange,
}: {
  id?: string;
  value?: string;
  placeholder: string;
  editMode: boolean;
  onChange: (nextValue: string) => void;
}) {
  return (
    <Input.Password
      id={id}
      value={value}
      placeholder={placeholder}
      onChange={(event) => onChange(event.target.value)}
      onFocus={(event) => {
        if (!editMode) {
          return;
        }
        if (event.target.value === PASSWORD_PLACEHOLDER) {
          onChange('');
        }
      }}
      onBlur={(event) => {
        if (!editMode) {
          return;
        }
        if (!event.target.value?.trim()) {
          onChange(PASSWORD_PLACEHOLDER);
        }
      }}
    />
  );
}

function InputRow({
  label,
  children,
  required = true,
  htmlFor,
  help,
}: {
  label: string;
  children: React.ReactNode;
  required?: boolean;
  htmlFor?: string;
  help?: string;
}) {
  return (
    <div className={styles.credentialFieldRow}>
      <label className={styles.credentialFieldLabel} htmlFor={htmlFor}>
        {required && <span className={styles.credentialRequiredMark}>*</span>}
        <span>{label}</span>
        {help && (
          <Tooltip title={help}>
            <QuestionCircleOutlined aria-label={help} />
          </Tooltip>
        )}
      </label>
      <div className={styles.credentialFieldControl}>{children}</div>
    </div>
  );
}

function renderPort(
  { item, index, shape, t, updateItem }: CredentialFieldProps,
  label = t('Collection.port', '端口'),
) {
  const key = shape === 'snmp' ? 'snmp_port' : shape === 'winsphere' ? 'https_port' : 'port';
  return (
    <InputRow label={label}>
      <InputNumber
        min={1}
        max={65535}
        className="!w-full"
        value={item[key]}
        onChange={(next) => updateItem(index, { [key]: next ?? undefined })}
      />
    </InputRow>
  );
}

function renderTls(
  { collectModelId, item, index, t, updateItem }: CredentialFieldProps,
  label = t('Collection.influxdbTask.verifyTls', '校验证书'),
) {
  return (
    <InputRow label={label}>
      <Switch
        disabled={collectModelId === 'smartx'}
        checked={collectModelId === 'smartx' || item.verify_tls !== false}
        onChange={(verify_tls) => updateItem(index, { verify_tls })}
      />
    </InputRow>
  );
}

function renderNetworkTransport({ item, index, t, updateItem }: CredentialFieldProps) {
  return (
    <>
      <InputRow label={t('Collection.credentialPool.transportProtocol', '连接协议')}>
        <Select
          value={normalizeNetworkTransport(item.transport_protocol)}
          options={[
            { label: 'SSH', value: 'ssh' },
            { label: 'Telnet', value: 'telnet' },
          ]}
          onChange={(nextValue) => {
            const transport_protocol = normalizeNetworkTransport(nextValue);
            updateItem(index, {
              transport_protocol,
              port: portForNetworkTransportSwitch(item.port, transport_protocol),
            });
          }}
        />
      </InputRow>
      {normalizeNetworkTransport(item.transport_protocol) === 'telnet' && (
        <Alert
          type="warning"
          showIcon
          message={t(
            'Collection.credentialPool.telnetWarning',
            'Telnet 明文传输账号口令，仅应在隔离管理网或设备只开放 TCP/23 时使用。',
          )}
        />
      )}
    </>
  );
}

function renderCloudLocation({
  item, index, t, updateItem, vault, cloudCredentialLabels, cloudRegionOptions,
  cloudRegionLoading, onCloudRegionRefresh, onCredentialFieldChange,
}: CredentialFieldProps) {
  return (
    <>
      {cloudCredentialLabels?.projectId && (
        <InputRow label={cloudCredentialLabels.projectId}>
          <Input
            value={item.projectId}
            placeholder={t('common.inputTip', '请输入')}
            onChange={(event) => {
              updateItem(index, {
                projectId: event.target.value,
                regionId: undefined,
                regionName: undefined,
              });
              if (!vault) onCredentialFieldChange?.('projectId');
            }}
          />
        </InputRow>
      )}
      <InputRow label={t('Collection.cloudTask.region', '区域')}>
        <div className={styles.credentialInlineControl}>
          <Select
            value={item.regionId}
            onChange={(nextValue, option) => {
              const label = Array.isArray(option) ? option[0]?.label : option?.label;
              updateItem(index, { regionId: nextValue, regionName: typeof label === 'string' ? label : undefined });
            }}
            loading={cloudRegionLoading}
            placeholder={t('common.selectTip', '请选择')}
            options={cloudRegionOptions}
          />
          <Button
            type="text"
            aria-label={t('common.refresh')}
            icon={<SyncOutlined spin={cloudRegionLoading} aria-hidden />}
            onClick={onCloudRegionRefresh}
            className={styles.credentialRefreshButton}
          />
        </div>
      </InputRow>
    </>
  );
}

function renderServiceAccount({
  collectModelId, item, index, editMode, t, updateItem,
}: CredentialFieldProps) {
  if (collectModelId !== 'redis' && collectModelId !== 'mongodb') return null;
  const redis = collectModelId === 'redis';
  return (
    <>
      <InputRow
        label={redis
          ? t('Collection.credentialPool.redisServiceUsername', 'Redis ACL 用户名')
          : t('Collection.credentialPool.mongoServiceUsername', 'MongoDB 用户名')}
        required={false}
        help={redis ? t(
          'Collection.credentialHelp.fields.redisServiceUsername',
          '可选。只在 Redis 6+ 使用 ACL 用户时填写。不要填写 SSH 登录账号。',
        ) : t(
          'Collection.credentialHelp.fields.mongoServiceUsername',
          'MongoDB 认证用户。和口令必须成对填写；都不填时只读取配置文件。',
        )}
      >
        <Input
          value={item.service_username}
          placeholder={t('common.inputTip', '请输入')}
          onChange={(event) => updateItem(index, { service_username: event.target.value })}
        />
      </InputRow>
      <InputRow
        label={redis
          ? t('Collection.credentialPool.redisServicePassword', 'Redis 口令')
          : t('Collection.credentialPool.mongoServicePassword', 'MongoDB 口令')}
        required={false}
        help={redis ? t(
          'Collection.credentialHelp.fields.redisServicePassword',
          'Redis requirepass 或 ACL 口令。留空表示实例没有访问口令。不会当作 SSH 密码。',
        ) : t(
          'Collection.credentialHelp.fields.mongoServicePassword',
          '上述 MongoDB 用户的口令。不会当作 SSH 密码。',
        )}
      >
        <SecretInput
          value={item.service_password}
          placeholder={t('common.inputTip', '请输入')}
          editMode={editMode}
          onChange={(nextValue) => updateItem(index, { service_password: nextValue })}
        />
      </InputRow>
      {!redis && (
        <InputRow
          label={t('Collection.credentialPool.mongoAuthSource', '认证库')}
          required={false}
          help={t(
            'Collection.credentialHelp.fields.mongoAuthSource',
            '认证库。不填时按 admin。',
          )}
        >
          <Input
            value={item.auth_source}
            placeholder="admin"
            onChange={(event) => updateItem(index, { auth_source: event.target.value })}
          />
        </InputRow>
      )}
    </>
  );
}

const VAULT_META_KEYS = new Set([
  'credential_id', 'credential_version', 'credential_source',
  'vault_credential_id', 'vault_actor_context', '_client_id',
  'vault_type_key',
]);

function renderVaultDynamicFields(fields: CredentialFieldProps) {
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

export default function CredentialFields(fields: CredentialFieldProps) {
  if (fields.vault) return renderVaultDynamicFields(fields);

  const {
    collectModelId, item, index, shape, editMode, showDatabase, showPort,
    onCredentialFieldChange, cloudCredentialLabels, credentialSchema, t, updateItem,
  } = fields;

  if (shape === 'winsphere') {
    return (
      <div className={styles.credentialFieldGrid}>
        {credentialSchema?.fields.map((field) => {
          const inputId = `winsphere-credential-${index}-${field.key}`;
          const label = t(field.label_key || field.key, field.label);
          const help = field.help
            ? t(field.help_key || `${field.key}.help`, field.help)
            : undefined;
          let control: React.ReactNode;
          if (field.type === 'password') {
            control = (
              <SecretInput
                id={inputId}
                value={item[field.key]}
                placeholder={t('common.inputTip', '请输入')}
                editMode={editMode}
                onChange={(value) => updateItem(index, { [field.key]: value })}
              />
            );
          } else if (field.type === 'integer') {
            control = (
              <InputNumber
                id={inputId}
                min={field.min}
                max={field.max}
                className="!w-full"
                value={item[field.key]}
                onChange={(value) =>
                  updateItem(index, { [field.key]: value ?? undefined })
                }
              />
            );
          } else if (field.type === 'boolean') {
            control = (
              <Switch
                id={inputId}
                checked={Boolean(item[field.key])}
                onChange={(value) => updateItem(index, { [field.key]: value })}
              />
            );
          } else {
            control = (
              <Input
                id={inputId}
                value={item[field.key]}
                placeholder={t('common.inputTip', '请输入')}
                onChange={(event) =>
                  updateItem(index, { [field.key]: event.target.value })
                }
              />
            );
          }
          return (
            <InputRow
              key={field.key}
              label={label}
              required={field.required}
              htmlFor={inputId}
              help={help}
            >
              {control}
            </InputRow>
          );
        })}
        {item.verify_tls === false && (
          <Alert
            type="warning"
            showIcon
            message={t(
              'Collection.platformApiTask.tlsWarning',
              '关闭证书校验会增加中间人攻击风险，仅应临时用于受信任网络中的自签名证书。',
            )}
          />
        )}
      </div>
    );
  }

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
            <InputRow label={t('Collection.SNMPTask.userName', '用户')}>
              <Input
                value={item.username}
                placeholder={t('common.inputTip', '请输入')}
                onChange={(event) => updateItem(index, { username: event.target.value })}
              />
            </InputRow>
            <InputRow label={t('Collection.SNMPTask.authPassword', '认证密码')}>
              <SecretInput
                value={item.authkey}
                placeholder={t('common.inputTip', '请输入')}
                editMode={editMode}
                onChange={(nextValue) => updateItem(index, { authkey: nextValue })}
              />
            </InputRow>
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
                <InputRow label={t('Collection.SNMPTask.encryptKey', '加密密钥')}>
                  <SecretInput
                    value={item.privkey}
                    placeholder={t('common.inputTip', '请输入')}
                    editMode={editMode}
                    onChange={(nextValue) => updateItem(index, { privkey: nextValue })}
                  />
                </InputRow>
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
        <InputRow label={t('user', '用户')}>
          <Input
            value={item.username}
            placeholder={t('Collection.PCTask.usernameTip', '支持域、本地和 UPN 表达')}
            onChange={(event) => updateItem(index, { username: event.target.value })}
          />
        </InputRow>
        <InputRow label={t('password', '密码')}>
          <SecretInput
            value={item.password}
            placeholder={t('common.inputTip', '请输入')}
            editMode={editMode}
            onChange={(nextValue) => updateItem(index, { password: nextValue })}
          />
        </InputRow>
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
        <InputRow label={t('user', '用户')}>
          <Input
            value={item.username}
            placeholder={t('common.inputTip', '请输入')}
            onChange={(event) => updateItem(index, { username: event.target.value })}
          />
        </InputRow>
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
            <InputRow label={t('Collection.PCTask.passphrase', '密码短语')} required={false}>
              <SecretInput
                value={item.passphrase}
                placeholder={t('Collection.PCTask.passphraseTip', '私钥有密码短语时填写')}
                editMode={editMode}
                onChange={(nextValue) => updateItem(index, { passphrase: nextValue })}
              />
            </InputRow>
          </>
        ) : (
          <InputRow label={t('password', '密码')}>
            <SecretInput
              value={item.password}
              placeholder={t('common.inputTip', '请输入')}
              editMode={editMode}
              onChange={(nextValue) => updateItem(index, { password: nextValue })}
            />
          </InputRow>
        )}
      </div>
    );
  }

  if (shape === 'cloud') {
    return (
      <div className={styles.credentialFieldGrid}>
        <InputRow
          label={cloudCredentialLabels?.accessKey || t('Collection.cloudTask.accessKey', '访问密钥')}
        >
          <Input
            value={item.accessKey}
            placeholder={t('common.inputTip', '请输入')}
            onChange={(event) => {
              updateItem(index, {
                accessKey: event.target.value,
                ...(editMode && item.accessSecret === PASSWORD_PLACEHOLDER ? { accessSecret: '' } : {}),
                regionId: undefined,
                regionName: undefined,
              });
              onCredentialFieldChange?.('accessKey');
            }}
            onFocus={(event) => {
              if (!editMode) {
                return;
              }
              if (event.target.value === PASSWORD_PLACEHOLDER) {
                updateItem(index, { accessKey: '' });
              }
            }}
            onBlur={(event) => {
              if (!editMode) {
                return;
              }
              if (!event.target.value?.trim()) {
                updateItem(index, { accessKey: PASSWORD_PLACEHOLDER });
              }
            }}
          />
        </InputRow>
        <InputRow
          label={cloudCredentialLabels?.accessSecret || t('Collection.cloudTask.accessSecret', '访问密钥 Secret')}
        >
          <SecretInput
            value={item.accessSecret}
            placeholder={t('common.inputTip', '请输入')}
            editMode={editMode}
            onChange={(nextValue) => {
              updateItem(index, {
                accessSecret: nextValue,
                ...(editMode && item.accessKey === PASSWORD_PLACEHOLDER ? { accessKey: '' } : {}),
                regionId: undefined,
                regionName: undefined,
              });
              onCredentialFieldChange?.('accessSecret');
            }}
          />
        </InputRow>
        {renderCloudLocation(fields)}
      </div>
    );
  }

  if (shape === 'influxdb') {
    return (
      <div className={styles.credentialFieldGrid}>
        <InputRow label={t('Collection.influxdbTask.scheme', '连接协议')}>
          <Select
            value={item.scheme || 'http'}
            options={[
              { label: 'HTTP', value: 'http' },
              { label: 'HTTPS', value: 'https' },
            ]}
            onChange={(scheme) => updateItem(index, { scheme })}
          />
        </InputRow>
        {renderPort(fields)}
        <InputRow
          label={t('Collection.influxdbTask.operatorToken', 'Operator Token')}
          required={false}
        >
          <SecretInput
            value={item.token}
            placeholder={t('Collection.influxdbTask.tokenPlaceholder', '选填，仅完整配置采集需要')}
            editMode={editMode}
            onChange={(token) => updateItem(index, { token })}
          />
        </InputRow>
        {renderTls(fields)}
        {item.scheme === 'https' && item.verify_tls === false && (
          <Alert
            type="warning"
            showIcon
            message={t(
              'Collection.influxdbTask.tlsWarning',
              '关闭证书校验会增加中间人攻击风险，仅应临时用于受信任网络中的自签名证书。',
            )}
          />
        )}
      </div>
    );
  }

  if (shape === 'platform_api') {
    return (
      <div className={styles.credentialFieldGrid}>
        {item.source !== undefined && (
          <InputRow label={t('Collection.smartxTask.source', '认证来源')}>
            <Input value={item.source} onChange={(event) => updateItem(index, { source: event.target.value })} />
          </InputRow>
        )}
        {item.user_type !== undefined && (
          <InputRow label={t('Collection.fusioncomputeTask.userType', '用户类型')}>
            <Input value={item.user_type} onChange={(event) => updateItem(index, { user_type: event.target.value })} />
          </InputRow>
        )}
        {item.tenant_id !== undefined && (
          <>
            <InputRow label={t('Collection.platformApiTask.tenantId', '租户 ID')}>
              <Input value={item.tenant_id} onChange={(event) => updateItem(index, { tenant_id: event.target.value })} />
            </InputRow>
            <InputRow label={t('Collection.azureTask.subscriptionId', '订阅 ID')}>
              <Input value={item.subscription_id} onChange={(event) => updateItem(index, { subscription_id: event.target.value })} />
            </InputRow>
            {item.resource_group !== undefined && (
              <InputRow label={t('Collection.azureLocalTask.resourceGroup', '资源组')}>
                <Input value={item.resource_group} onChange={(event) => updateItem(index, { resource_group: event.target.value })} />
              </InputRow>
            )}
            {item.cluster_name !== undefined && (
              <InputRow label={t('Collection.azureLocalTask.clusterName', '集群名称')}>
                <Input value={item.cluster_name} onChange={(event) => updateItem(index, { cluster_name: event.target.value })} />
              </InputRow>
            )}
            {item.azure_cloud !== undefined && (
              <InputRow label={t('Collection.azureLocalTask.cloud', '云环境')}>
                <Select
                  value={item.azure_cloud}
                  options={[
                    { label: 'AzureCloud', value: 'AzureCloud' },
                    { label: 'AzureChinaCloud', value: 'AzureChinaCloud' },
                    { label: 'AzureUSGovernment', value: 'AzureUSGovernment' },
                  ]}
                  onChange={(azure_cloud) => updateItem(index, { azure_cloud })}
                />
              </InputRow>
            )}
            {item.resource_uri !== undefined && (
              <InputRow label={t('Collection.azureLocalTask.resourceUri', '集群资源路径')} required={false}>
                <Input value={item.resource_uri} onChange={(event) => updateItem(index, { resource_uri: event.target.value })} />
              </InputRow>
            )}
          </>
        )}
        {item.user_domain_name !== undefined && (
          <>
            <InputRow label={t('Collection.platformApiTask.userDomainName', '用户域名称')}>
              <Input value={item.user_domain_name} onChange={(event) => updateItem(index, { user_domain_name: event.target.value })} />
            </InputRow>
            <InputRow label={t('Collection.platformApiTask.projectId', '项目 ID')} required={false}>
              <Input value={item.project_id} onChange={(event) => updateItem(index, { project_id: event.target.value })} />
            </InputRow>
          </>
        )}

        {item.region !== undefined && (
          <InputRow label={t('Collection.cloudTask.region', '区域')} required={false}>
            <Input value={item.region} onChange={(event) => updateItem(index, { region: event.target.value })} />
          </InputRow>
        )}
        {item.api_version !== undefined && (
          <InputRow label={t('Collection.api_version', 'API 版本')}>
            <Input disabled={collectModelId === 'manageone'} value={item.api_version} onChange={(event) => updateItem(index, { api_version: event.target.value })} />
          </InputRow>
        )}
        {item.scheme !== undefined && (
          <InputRow label={t('Collection.influxdbTask.scheme', '连接协议')}>
            <Select value={item.scheme} options={['http', 'https'].map((value) => ({ label: value.toUpperCase(), value }))}
              onChange={(scheme) => updateItem(index, { scheme })} />
          </InputRow>
        )}

        <InputRow label={item.tenant_id !== undefined ? t('Collection.platformApiTask.clientId', '应用 ID') : t('user', '用户')}>
          <Input
            value={item.username}
            placeholder={t('common.inputTip', '请输入')}
            onChange={(event) => updateItem(index, { username: event.target.value })}
          />
        </InputRow>
        <InputRow label={item.tenant_id !== undefined ? t('Collection.platformApiTask.clientSecret', '客户端密钥') : t('password', '密码')}>
          <SecretInput
            value={item.password}
            placeholder={t('common.inputTip', '请输入')}
            editMode={editMode}
            onChange={(password) => updateItem(index, { password })}
          />
        </InputRow>
        {showPort && renderPort(fields, collectModelId === 'openstack'
          ? t('Collection.platformApiTask.identityPort', '认证服务端口')
          : t('Collection.port', '端口'))}
        {collectModelId !== 'azure' && collectModelId !== 'azurelocal_cmdb' && renderTls(fields)}
        {item.verify_tls === false && (
          <Alert
            type="warning"
            showIcon
            message={t(
              'Collection.platformApiTask.tlsWarning',
              '关闭证书校验会增加中间人攻击风险，仅应临时用于受信任网络中的自签名证书。',
            )}
          />
        )}
      </div>
    );
  }

  return (
    <div className={styles.credentialFieldGrid}>
      {shape === 'network_config_file' && renderNetworkTransport(fields)}
      <InputRow
        label={shape === 'sql' || shape === 'vm' ? t('Collection.VMTask.username', '用户') : t('user', '用户')}
      >
        <Input
          value={shape === 'sql' ? item.user : item.username}
          placeholder={t('common.inputTip', '请输入')}
          onChange={(event) => updateItem(index, shape === 'sql' ? { user: event.target.value } : { username: event.target.value })}
        />
      </InputRow>
      <InputRow
        label={shape === 'sql' || shape === 'vm' ? t('Collection.VMTask.password', '密码') : t('password', '密码')}
      >
        <SecretInput
          value={item.password}
          placeholder={t('common.inputTip', '请输入')}
          editMode={editMode}
          onChange={(nextValue) => updateItem(index, { password: nextValue })}
        />
      </InputRow>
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
        <InputRow label={t('Collection.database', '数据库')}>
          <Input
            value={item.database}
            placeholder={t('common.inputTip', '请输入')}
            onChange={(event) => updateItem(index, { database: event.target.value })}
          />
        </InputRow>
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
        <InputRow label={t('Collection.credentialPool.enablePassword', '特权密码')} required={false}>
          <SecretInput
            value={item.enable_password}
            placeholder={t('common.inputTip', '请输入')}
            editMode={editMode}
            onChange={(nextValue) => updateItem(index, { enable_password: nextValue })}
          />
        </InputRow>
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
