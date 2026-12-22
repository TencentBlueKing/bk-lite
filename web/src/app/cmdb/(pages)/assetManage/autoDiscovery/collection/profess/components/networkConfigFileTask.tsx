'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Form, Input, Spin, Tooltip } from 'antd';
import { InfoCircleOutlined } from '@ant-design/icons';
import { useUserInfoContext } from '@/context/userInfo';
import { useTranslation } from '@/utils/i18n';
import { initializeAssetTask } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import CredentialPoolEditor from './credentialPoolEditor';
import { getCleanupFormValues, getCycleFormValues } from '../hooks/useTaskForm';
import {
  NETWORK_CONFIG_FILE_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
  validateNetworkConfigCommands,
} from '@/app/cmdb/constants/professCollection';
import { buildCredentialPool, normalizeCredentialPool, trimFormString } from '../hooks/formatTaskValues';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import { useCollectApi } from '@/app/cmdb/api';
import { resolveCredentialHelp } from './credentialHelp';

const DEFAULT_BRAND_LABELS = [
  'Huawei',
  'H3C / HP Comware',
  'Cisco',
  'Juniper',
  'F5',
  'Fortinet',
];

const NetworkConfigFileTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { selectedGroup } = useUserInfoContext();
  const copyTaskData = useAssetManageStore((state) => state.copyTaskData);
  const collectApi = useCollectApi();
  const formatBrandTip = (labels: string[]) =>
    t('Collection.networkConfigFileTask.supportedVendors', '当前支持厂商：{vendors}', {
      vendors: labels.join(
        t('Collection.networkConfigFileTask.vendorSeparator', '、')
      ),
    });
  const [brandTip, setBrandTip] = useState(() => formatBrandTip(DEFAULT_BRAND_LABELS));
  const { model_id: modelId } = modelItem;
  const initialFormValues = useMemo(
    () => ({
      ...NETWORK_CONFIG_FILE_FORM_INITIAL_VALUES,
      organization: selectedGroup ? [Number(selectedGroup.id)] : [],
    }),
    [selectedGroup]
  );

  const task = useCollectionTask(props, {
    initialValues: initialFormValues,
    formatValues: (values, baseData) => {
      const selectedData = baseRef.current?.selectedData || [];
      const needEnable = (values.credentialPool || []).some((item: any) => {
        const enablePassword = trimFormString(item?.enable_password);
        return Boolean(enablePassword);
      });

      return {
        ...baseData,
        ip_range: '',
        instances: selectedData,
        credential: buildCredentialPool(values.credentialPool, (item) => {
          const credential: Record<string, any> = {};
          const username = trimFormString(item.username);
          const password = trimFormString(item.password);
          const enablePassword = trimFormString(item.enable_password);
          if (item.credential_id) {
            credential.credential_id = item.credential_id;
          }
          if (username !== undefined) {
            credential.username = username;
          }
          if (password && password !== PASSWORD_PLACEHOLDER) {
            credential.password = password;
          }
          // 空串表示清空；编辑占位符交给后端保留原特权密码。
          credential.enable_password = enablePassword ?? '';
          if (item.port !== undefined && item.port !== null && item.port !== '') {
            credential.port = item.port;
          }
          credential.transport_protocol = String(item.transport_protocol || 'ssh').toLowerCase() === 'telnet'
            ? 'telnet'
            : 'ssh';
          return credential;
        }),
        params: {
          ...baseData.params,
          config_name: values.configName?.trim(),
          commands: values.commands,
          need_enable: needEnable,
        },
      };
    },
  });
  const { form, baseRef } = task;

  useEffect(() => {
    collectApi.getNetworkConfigBrands().then((data: any) => {
      const labels = (data?.items || []).map((item: any) => item.label).filter(Boolean);
      if (labels.length) {
        setBrandTip(formatBrandTip(labels));
      }
    });
  }, [collectApi, t]);

  const buildFormValues = (values: any, isCopy: boolean) => ({
    ...NETWORK_CONFIG_FILE_FORM_INITIAL_VALUES,
    credentialPool: normalizeCredentialPool(values.credential).map((item) => ({
      ...item,
      transport_protocol: String(item.transport_protocol || 'ssh').toLowerCase() === 'telnet'
        ? 'telnet'
        : 'ssh',
      password: isCopy ? '' : PASSWORD_PLACEHOLDER,
      enable_password: isCopy || !item.enable_password ? '' : PASSWORD_PLACEHOLDER,
    })),
    ...getCleanupFormValues(values),
    ...getCycleFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    accessPointId: values.access_point?.[0]?.id,
    ip_precheck: Boolean(values.params?.ip_precheck),
    configName: values.params?.config_name || '',
    commands: values.params?.commands || '',
  });

  useEffect(() => {
    initializeAssetTask(task, copyTaskData, initialFormValues, buildFormValues);
  }, [modelId, copyTaskData, editId, form, initialFormValues]);

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={t('Collection.networkConfigFileTask.chooseNetworkDevice', '选择网络设备')}
        assetOptionLabel={t('Collection.networkConfigFileTask.chooseNetworkDevice', '选择网络设备')}
        timeoutProps={{
          min: 1,
          addonAfter: t('Collection.k8sTask.second', '秒'),
        }}
      >
        <Alert
          type="info"
          showIcon
          className="mb-4"
          message={(
            <span>
              {brandTip}
              <Tooltip title={t('Collection.networkConfigFileTask.unsupportedInstance', '缺少厂商或厂商不支持的实例不可选择')}>
                <InfoCircleOutlined className="ml-1 text-[var(--color-text-4)]" />
              </Tooltip>
            </span>
          )}
        />

        <Form.Item
          label={t('Collection.networkConfigFileTask.configName', '配置名称')}
          name="configName"
          rules={[{ required: true, message: t('Collection.networkConfigFileTask.configNameRequired', '请输入配置名称') }]}
        >
          <Input autoComplete="off" placeholder={t('Collection.networkConfigFileTask.configNamePlaceholder', '例如 running-config')} />
        </Form.Item>

        <Form.Item
          label={t('Collection.networkConfigFileTask.commands', '采集命令')}
          name="commands"
          rules={[
            {
              validator: async (_, value) => {
                const error = validateNetworkConfigCommands(value, t);
                if (error) {
                  throw new Error(error);
                }
              },
            },
          ]}
        >
          <Input.TextArea
            autoComplete="off"
            rows={6}
            placeholder={t(
              'Collection.networkConfigFileTask.commandsPlaceholder',
              '每行一条命令，例如：\nshow running-config\nshow version'
            )}
          />
        </Form.Item>

        <Form.Item name="credentialPool">
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="network_config_file"
            credentialHelp={resolveCredentialHelp(modelItem, t)}
            editMode={Boolean(editId)}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default NetworkConfigFileTask;
