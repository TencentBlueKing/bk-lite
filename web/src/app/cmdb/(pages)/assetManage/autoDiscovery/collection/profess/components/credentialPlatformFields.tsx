import React from 'react';
import { Alert, Input, InputNumber, Select, Switch } from 'antd';
import { PASSWORD_PLACEHOLDER } from '@/app/cmdb/constants/professCollection';
import { InputRow, SecretInput, renderCloudLocation, renderPort, renderSecretField, renderTextField, renderTls, type CredentialFieldProps } from './credentialFieldControls';
import styles from '../index.module.scss';

export function renderPlatformCredentialFields(fields: CredentialFieldProps): React.ReactNode | null {
  const { collectModelId, item, index, shape, editMode, showPort, onCredentialFieldChange, cloudCredentialLabels, credentialSchema, t, updateItem } = fields;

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
        {renderSecretField(fields, 'token', t('Collection.influxdbTask.operatorToken', 'Operator Token'), {
          required: false,
          placeholder: t('Collection.influxdbTask.tokenPlaceholder', '选填，仅完整配置采集需要'),
        })}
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
          renderTextField(fields, 'source', t('Collection.smartxTask.source', '认证来源'))
        )}
        {item.user_type !== undefined && (
          renderTextField(fields, 'user_type', t('Collection.fusioncomputeTask.userType', '用户类型'))
        )}
        {item.tenant_id !== undefined && (
          <>
            {renderTextField(fields, 'tenant_id', t('Collection.platformApiTask.tenantId', '租户 ID'))}
            {renderTextField(fields, 'subscription_id', t('Collection.azureTask.subscriptionId', '订阅 ID'))}
            {item.resource_group !== undefined && (
              renderTextField(fields, 'resource_group', t('Collection.azureLocalTask.resourceGroup', '资源组'))
            )}
            {item.cluster_name !== undefined && (
              renderTextField(fields, 'cluster_name', t('Collection.azureLocalTask.clusterName', '集群名称'))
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
              renderTextField(fields, 'resource_uri', t('Collection.azureLocalTask.resourceUri', '集群资源路径'), { required: false })
            )}
          </>
        )}
        {item.user_domain_name !== undefined && (
          <>
            {renderTextField(fields, 'user_domain_name', t('Collection.platformApiTask.userDomainName', '用户域名称'))}
            {renderTextField(fields, 'project_id', t('Collection.platformApiTask.projectId', '项目 ID'), { required: false })}
          </>
        )}

        {item.region !== undefined && (
          renderTextField(fields, 'region', t('Collection.cloudTask.region', '区域'), { required: false })
        )}
        {item.api_version !== undefined && (
          renderTextField(fields, 'api_version', t('Collection.api_version', 'API 版本'), { disabled: collectModelId === 'manageone' })
        )}
        {item.scheme !== undefined && (
          <InputRow label={t('Collection.influxdbTask.scheme', '连接协议')}>
            <Select value={item.scheme} options={['http', 'https'].map((value) => ({ label: value.toUpperCase(), value }))}
              onChange={(scheme) => updateItem(index, { scheme })} />
          </InputRow>
        )}

        {renderTextField(fields, 'username', item.tenant_id !== undefined ? t('Collection.platformApiTask.clientId', '应用 ID') : t('user', '用户'), { placeholder: t('common.inputTip', '请输入') })}
        {renderSecretField(fields, 'password', item.tenant_id !== undefined ? t('Collection.platformApiTask.clientSecret', '客户端密钥') : t('password', '密码'))}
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

  return null;
}
