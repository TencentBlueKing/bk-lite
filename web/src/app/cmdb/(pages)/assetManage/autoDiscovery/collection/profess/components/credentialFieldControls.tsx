import React from 'react';
import { Alert, Button, Input, InputNumber, Select, Switch, Tooltip } from 'antd';
import { QuestionCircleOutlined, SyncOutlined } from '@ant-design/icons';
import { PASSWORD_PLACEHOLDER } from '@/app/cmdb/constants/professCollection';
import type { CredentialPoolItem, CredentialSchema } from '@/app/cmdb/types/autoDiscovery';
import styles from '../index.module.scss';

export type CredentialShape = 'ssh' | 'sql' | 'snmp' | 'config_file' | 'network_config_file' | 'vm' | 'winsphere' | 'cloud' | 'ipmi' | 'redfish' | 'winrm' | 'macos_ssh' | 'influxdb' | 'platform_api';

export interface CredentialFieldProps {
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

export const IPMI_PRIVILEGE_OPTIONS = [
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

export function SecretInput({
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

export function InputRow({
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

export function renderTextField(
  { item, index, updateItem }: CredentialFieldProps,
  key: string,
  label: string,
  { placeholder, required = true, help, disabled }: {
    placeholder?: string;
    required?: boolean;
    help?: string;
    disabled?: boolean;
  } = {},
) {
  return (
    <InputRow label={label} required={required} help={help}>
      <Input
        value={item[key]}
        placeholder={placeholder}
        disabled={disabled}
        onChange={(event) => updateItem(index, { [key]: event.target.value })}
      />
    </InputRow>
  );
}

export function renderSecretField(
  { item, index, editMode, t, updateItem }: CredentialFieldProps,
  key: string,
  label: string,
  { placeholder = t('common.inputTip', '请输入'), required = true, help }: {
    placeholder?: string;
    required?: boolean;
    help?: string;
  } = {},
) {
  return (
    <InputRow label={label} required={required} help={help}>
      <SecretInput
        value={item[key]}
        placeholder={placeholder}
        editMode={editMode}
        onChange={(nextValue) => updateItem(index, { [key]: nextValue })}
      />
    </InputRow>
  );
}

export function renderPort(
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

export function renderTls(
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

export function renderNetworkTransport({ item, index, t, updateItem }: CredentialFieldProps) {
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

export function renderCloudLocation({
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

export function renderServiceAccount(fields: CredentialFieldProps) {
  const { collectModelId, t } = fields;
  if (collectModelId !== 'redis' && collectModelId !== 'mongodb') return null;
  const redis = collectModelId === 'redis';
  const username = redis
    ? t('Collection.credentialPool.redisServiceUsername', 'Redis ACL 用户名')
    : t('Collection.credentialPool.mongoServiceUsername', 'MongoDB 用户名');
  const password = redis
    ? t('Collection.credentialPool.redisServicePassword', 'Redis 口令')
    : t('Collection.credentialPool.mongoServicePassword', 'MongoDB 口令');
  return (
    <>
      {renderTextField(fields, 'service_username', username, {
        required: false,
        placeholder: t('common.inputTip', '请输入'),
        help: redis ? t(
          'Collection.credentialHelp.fields.redisServiceUsername',
          '可选。只在 Redis 6+ 使用 ACL 用户时填写。不要填写 SSH 登录账号。',
        ) : t(
          'Collection.credentialHelp.fields.mongoServiceUsername',
          'MongoDB 认证用户。和口令必须成对填写；都不填时只读取配置文件。',
        ),
      })}
      {renderSecretField(fields, 'service_password', password, {
        required: false,
        help: redis ? t(
          'Collection.credentialHelp.fields.redisServicePassword',
          'Redis requirepass 或 ACL 口令。留空表示实例没有访问口令。不会当作 SSH 密码。',
        ) : t(
          'Collection.credentialHelp.fields.mongoServicePassword',
          '上述 MongoDB 用户的口令。不会当作 SSH 密码。',
        ),
      })}
      {!redis && renderTextField(fields, 'auth_source', t('Collection.credentialPool.mongoAuthSource', '认证库'), {
        required: false,
        placeholder: 'admin',
        help: t('Collection.credentialHelp.fields.mongoAuthSource', '认证库。不填时按 admin。'),
      })}
    </>
  );
}
