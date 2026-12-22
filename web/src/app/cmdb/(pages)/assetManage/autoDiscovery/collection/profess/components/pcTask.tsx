'use client';

import React, { useEffect, useState } from 'react';
import { formatRangeOrAssets, initializeRangeTask } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { useTranslation } from '@/utils/i18n';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import { PC_FORM_INITIAL_VALUES } from '@/app/cmdb/constants/professCollection';
import {
  buildPCFormValues,
  buildPCSubmitPayload,
  getPCCredentialShape,
  getPCDefaults,
  PCOSType,
} from '../utils/pcTask';
import { Form, message, Select, Spin } from 'antd';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import CredentialPoolEditor from './credentialPoolEditor';
import { useCollectApi } from '@/app/cmdb/api';
import { buildPCCredentialHelp } from './credentialHelp';

const PCTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;
  const collectApi = useCollectApi();
  const [testLoading, setTestLoading] = useState(false);

  const task = useCollectionTask(props, {
    initialValues: { ...PC_FORM_INITIAL_VALUES, ...getPCDefaults('windows') },
    formatValues: (values, baseData) => {
      const targets = formatRangeOrAssets(baseRef.current, values);
      const device = buildPCSubmitPayload({
        osType: values.osType,
        credentialPool: values.credentialPool,
      });
      return {
        ...baseData,
        ...targets,
        ...device,
        params: { ...baseData.params, ...device.params },
      };
    },
  });
  const { form, baseRef } = task;

  const osType: PCOSType = Form.useWatch('osType', form) || 'windows';

  // 构建表单值，用于复制任务和编辑任务中回填表单数据（true:复制任务，false:编辑任务）
  const buildFormValues = (
    values: any,
    isCopy: boolean,
    ipRange?: string[],
  ) => ({
    ...values,
    ipRange,
    ...getCleanupFormValues(values),
    ...buildPCFormValues(values, isCopy),
  });

  useEffect(() => {
    initializeRangeTask(task, copyTaskData, task.initialValues, buildFormValues);
  }, [modelId, copyTaskData, setCopyTaskData]);

  // 新建时切换 OS：重置为该 OS 的默认凭据，清空另一种 OS 的秘密值
  const handleOSChange = (nextOS: PCOSType) => {
    form.setFieldsValue({
      osType: nextOS,
      credentialPool: getPCDefaults(nextOS).credentialPool,
    });
  };

  const resolveTestHost = (): string => {
    const values = form.getFieldsValue();
    if (baseRef.current?.collectionType === 'ip') {
      return values.ipRange?.[0] || '';
    }
    const firstAsset: any = baseRef.current?.selectedData?.[0];
    return firstAsset?.ip_addr || firstAsset?.inst_name || '';
  };

  const handleTest = async () => {
    const values = form.getFieldsValue();
    const host = resolveTestHost();
    if (!host) {
      message.warning(t('Collection.PCTask.testNeedsTarget'));
      return;
    }
    const firstCredential = (values.credentialPool || [])[0] || {};
    if (firstCredential.credential_source === 'vault' && !firstCredential.vault_credential_id) {
      message.warning('请选择已有凭据');
      return;
    }
    const payload: Record<string, any> = {
      os_type: values.osType,
      host,
      access_point_id: values.accessPointId,
      credential: {
        ...(firstCredential.credential_source === 'vault' ? {
          credential_source: 'vault',
          vault_credential_id: firstCredential.vault_credential_id,
          vault_type_key: firstCredential.vault_type_key,
        } : {
          username: firstCredential.username,
          password: firstCredential.password,
          private_key: firstCredential.private_key,
          passphrase: firstCredential.passphrase,
        }),
        port: firstCredential.port,
      },
    };
    if (values.osType === 'windows') {
      payload.winrm_scheme = firstCredential.scheme || 'https';
      payload.winrm_transport = 'ntlm';
      payload.winrm_cert_validation = Boolean(firstCredential.certValidation);
    }
    if (editId) {
      payload.task_id = editId;
    }
    try {
      setTestLoading(true);
      const result = await collectApi.pcTestConnection(payload);
      if (result?.success) {
        message.success(
          `${t('Collection.PCTask.testSuccess')}：${result.inst_name}`
        );
      } else {
        message.error(
          result?.message || t('Collection.PCTask.testFailed')
        );
      }
    } finally {
      setTestLoading(false);
    }
  };

  return (
    <Spin spinning={task.loading || testLoading}>
      <CollectionTaskForm
        task={task}
        onTest={handleTest}
        instPlaceholder={`${t('Collection.chooseAsset')}`}
        timeoutProps={{
          min: 30,
          addonAfter: t('Collection.k8sTask.second'),
        }}
      >
        <Form.Item
          name="osType"
          label={t('Collection.PCTask.osType')}
          rules={[{ required: true, message: t('common.selectTip') }]}
        >
          <Select
            disabled={Boolean(editId)}
            onChange={handleOSChange}
            options={[
              { label: 'Windows', value: 'windows' },
              { label: 'macOS', value: 'macos' },
            ]}
          />
        </Form.Item>
        <Form.Item name="credentialPool">
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys?.filter((key) => osType === 'windows' ? key === 'winrm' : key === 'ssh')}
            credentialShape={getPCCredentialShape(osType)}
            editMode={Boolean(editId)}
            credentialHelp={buildPCCredentialHelp(osType, t)}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default PCTask;
