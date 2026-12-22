'use client';

import React, { useEffect } from 'react';
import { Form, Spin } from 'antd';

import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import { useTranslation } from '@/utils/i18n';

import { getCleanupFormValues } from '../hooks/useTaskForm';
import { normalizeCredentialPool } from '../hooks/formatTaskValues';
import { restoreRangeOrAssets } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import CredentialPoolEditor from './credentialPoolEditor';
import { buildInfluxdbCredentialHelp } from './credentialHelp';
import {
  buildInfluxdbTarget,
  buildInfluxdbCredential,
  createInfluxdbCredential,
  restoreInfluxdbCredential,
  validateInfluxdbCredential,
} from './influxdbCredential';

const InfluxdbTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const modelId = modelItem.model_id;
  const initialValues = {
    credentialPool: [createInfluxdbCredential()],
    timeout: 120,
  };

  const task = useCollectionTask(props, {
    initialValues,
    formatValues: (values, baseData) => {
      const credential = normalizeCredentialPool(values.credentialPool)[0]
        || createInfluxdbCredential();
      const target = buildInfluxdbTarget(
        values.instUuid,
        baseRef.current?.instOptions || [],
      );

      return {
        ...baseData,
        ...target,
        credential: [buildInfluxdbCredential(credential)],
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean, ipRange?: string[]) => ({
    ...getCleanupFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    accessPointId: values.access_point?.[0]?.id,
    instUuid: values.instances?.[0]?.inst_uuid,
    ipRange,
    credentialPool: [
      restoreInfluxdbCredential(
        normalizeCredentialPool(values.credential)[0] || createInfluxdbCredential(),
        isCopy,
      ),
    ],
  });

  useEffect(() => {
    const initForm = async () => {
      const values = copyTaskData || (editId ? await fetchTaskDetail(editId) : null);
      if (!values) {
        form.setFieldsValue(initialValues);
        return;
      }
      const ipRange = restoreRangeOrAssets(baseRef.current, values);
      form.setFieldsValue(buildFormValues(values, Boolean(copyTaskData), ipRange));
    };
    initForm();
  }, [modelId, copyTaskData, setCopyTaskData]);

  const validateCredential = (_: unknown, value: any[]) => {
    const credential = normalizeCredentialPool(value)[0] || createInfluxdbCredential();
    const invalidField = validateInfluxdbCredential(credential);
    if (invalidField) {
      return Promise.reject(
        new Error(
          invalidField === 'scheme'
            ? t('Collection.influxdbTask.invalidScheme', '请选择 HTTP 或 HTTPS')
            : invalidField === 'vault_credential_id'
              ? '请选择已有凭据'
              : t('Collection.influxdbTask.invalidPort', '请输入 1–65535 的有效端口'),
        ),
      );
    }
    return Promise.resolve();
  };

  // Operator Token 是可选的；填写后才会读取 /api/v2/config。
  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={t('Collection.chooseAsset')}
        singleInstanceOnly
      >
        <Form.Item
          name="credentialPool"
          rules={[{ validator: validateCredential }]}
          validateTrigger={[]}
        >
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="influxdb"
            editMode={Boolean(editId)}
            maxCount={1}
            allowAdd={false}
            allowRemove={false}
            showCount={false}
            credentialHelp={buildInfluxdbCredentialHelp(t)}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default InfluxdbTask;
