'use client';

import React, { useEffect } from 'react';
import { restoreRangeOrAssets } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { useTranslation } from '@/utils/i18n';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import {
  HOST_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { buildCredentialPool, normalizeCredentialPool, trimFormString } from '../hooks/formatTaskValues';
import { Form, Spin, Alert } from 'antd';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import CredentialPoolEditor from './credentialPoolEditor';
import { resolveCredentialHelp } from './credentialHelp';
import styles from '../index.module.scss';

const HostTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;

  const task = useCollectionTask(props, {
    initialValues: HOST_FORM_INITIAL_VALUES,
    formatValues: (values, baseData) => {
      const collectType = baseRef.current?.collectionType;
      const ipRange = values.ipRange?.length ? values.ipRange : undefined;
      const selectedData = baseRef.current?.selectedData;

      let instanceData;
      if (collectType === 'ip') {
        instanceData = {
          ip_range: (ipRange || []).join('-'),
          instances: [],
        };
      } else {
        instanceData = {
          ip_range: '',
          instances: collectType === 'host'
            ? (selectedData || []).map(({ inst_uuid }) => ({ inst_uuid }))
            : selectedData || [],
        };
      }

      return {
        ...baseData,
        ...instanceData,
        params: {
          ...form.getFieldValue('params'),
          ...baseData.params,
          ...(modelItem.supports_host_discovery ? { target_source: collectType } : {}),
        },
        credential: buildCredentialPool(values.credentialPool, (item) => {
          const credential: Record<string, any> = {};
          if (item.credential_id) {
            credential.credential_id = item.credential_id;
          }
          const username = trimFormString(item.username);
          const password = trimFormString(item.password);
          if (username !== undefined) {
            credential.username = username;
          }
          if (password && password !== PASSWORD_PLACEHOLDER) {
            credential.password = password;
          }
          if (modelId === 'redis' || modelId === 'mongodb') {
            const serviceUsername = trimFormString(item.service_username);
            const servicePassword = trimFormString(item.service_password);
            credential.service_username = serviceUsername || '';
            if (servicePassword && servicePassword !== PASSWORD_PLACEHOLDER) {
              credential.service_password = servicePassword;
            } else if (!servicePassword) {
              credential.service_password = '';
            }
            if (modelId === 'mongodb') {
              credential.auth_source = trimFormString(item.auth_source) || '';
            }
          }
          if (item.port !== undefined && item.port !== null && item.port !== '') {
            credential.port = item.port;
          }
          return credential;
        }),
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  // 构建表单值，用于复制任务和编辑任务中回填表单数据（true:复制任务，false:编辑任务）
  const buildFormValues = (
    values: any,
    isCopy: boolean,
    ipRange?: string[],
  ) => ({
    credentialPool: normalizeCredentialPool(values.credential).map((item) => ({
      ...item,
      password: isCopy ? '' : PASSWORD_PLACEHOLDER,
      service_password: isCopy ? '' : (item.service_password ? PASSWORD_PLACEHOLDER : ''),
    })),
    ipRange,
    ...getCleanupFormValues(values),
    ...values,
    ip_precheck: Boolean(values.params?.ip_precheck),
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    accessPointId: values.access_point?.[0]?.id,
  });

  useEffect(() => {
    const initForm = async () => {
      if (copyTaskData || editId) {
        const values = copyTaskData || await fetchTaskDetail(editId!);
        const source = values.params?.target_source === 'host' ? 'host' : 'asset';
        const ipRange = restoreRangeOrAssets(baseRef.current, values, source);
        form.setFieldsValue(buildFormValues(values, Boolean(copyTaskData), ipRange));
      } else {
        form.setFieldsValue({
          ...HOST_FORM_INITIAL_VALUES,
          credentialPool: [{ port: '22' }],
        });
      }
    };
    initForm();
  }, [modelId, copyTaskData, setCopyTaskData]);

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={`${t('Collection.chooseAsset')}`}
      >
        {modelItem.type === 'job' && <Alert
          type="info"
          showIcon
          className={`${styles.formFieldHint} mb-4`}
          message={t(['brocade_fc', 'cisco_fc'].includes(modelId)
            ? 'Collection.deviceJobCredentialTip'
            : ['redis', 'mongodb'].includes(modelId)
              ? 'Collection.serviceCredentialTip'
              : 'Collection.hostCredentialOptionalTip')}
        />}
        <Form.Item name="credentialPool">
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="ssh"
            collectModelId={modelId}
            editMode={Boolean(editId)}
            credentialHelp={modelItem.type === 'job' ? resolveCredentialHelp(modelItem, t) : undefined}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default HostTask;
