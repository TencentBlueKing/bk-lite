'use client';

import React, { useEffect, useMemo } from 'react';
import { Form, Spin } from 'antd';

import {
  CYCLE_OPTIONS,
  ENTER_TYPE,
} from '@/app/cmdb/constants/professCollection';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import { useTranslation } from '@/utils/i18n';

import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import CredentialPoolEditor from './credentialPoolEditor';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import { normalizeCredentialPool } from '../hooks/formatTaskValues';
import {
  buildWinSphereCredential,
  createWinSphereCredential,
  restoreWinSphereCredential,
  validateWinSphereCredential,
} from './winsphereCredential';
import { resolveCredentialHelp } from './credentialHelp';

const BASE_INITIAL_VALUES = {
  instUuid: undefined,
  cycle: CYCLE_OPTIONS.INTERVAL,
  intervalValue: 30,
  enterType: ENTER_TYPE.AUTOMATIC,
  timeout: 600,
  cleanupStrategy: 'no_cleanup',
  cleanupDays: 3,
};

const WinSphereTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const modelId = modelItem.model_id;
  const credentialSchema = modelItem.credential_schema!;
  const initialValues = useMemo(
    () => ({
      ...BASE_INITIAL_VALUES,
      credentialPool: [createWinSphereCredential(credentialSchema)],
    }),
    [credentialSchema],
  );

  const task = useCollectionTask(props, {
    initialValues,
    formatValues: (values, baseData) => {
      const instance = baseRef.current?.instOptions?.find(
        (item) => item.value === values.instUuid,
      );
      const credentialValue =
        normalizeCredentialPool(values.credentialPool)[0] || {};

      return {
        ...baseData,
        instances: instance?.origin && [instance.origin],
        credential: buildWinSphereCredential(
          credentialValue,
          credentialSchema,
        ),
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean) => ({
    ...getCleanupFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    enterType:
      values.input_method === 0 ? ENTER_TYPE.AUTOMATIC : ENTER_TYPE.APPROVAL,
    accessPointId: values.access_point?.[0]?.id,
    organization: values.team || [],
    credentialPool: [
      restoreWinSphereCredential(
        values.credential,
        isCopy,
        credentialSchema,
      ),
    ],
    instUuid: values.instances?.[0]?.inst_uuid,
  });

  useEffect(() => {
    const initialize = async () => {
      if (copyTaskData) {
        form.setFieldsValue(buildFormValues(copyTaskData, true));
        setCopyTaskData(null);
      } else if (editId) {
        const values = await fetchTaskDetail(editId);
        form.setFieldsValue(buildFormValues(values, false));
      } else {
        form.setFieldsValue(initialValues);
      }
    };
    initialize();
  }, [modelId, editId]);

  const validateCredential = (_: unknown, value?: any[]) => {
    const credential =
      normalizeCredentialPool(value)[0]
      || createWinSphereCredential(credentialSchema);
    const invalidField = validateWinSphereCredential(
      credential,
      credentialSchema,
    );
    if (!invalidField) return Promise.resolve();
    const field = credentialSchema.fields.find(
      (candidate) => candidate.key === invalidField,
    );
    const label = field
      ? t(field.label_key || field.key, field.label)
      : invalidField;
    return Promise.reject(
      new Error(`${t('common.inputMsg')}${label}`),
    );
  };

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={`${t('common.select')} ${t(
          'Collection.WinSphereTask.platform',
          'WinSphere管理平台',
        )}`}
      >
        <Form.Item
          name="credentialPool"
          rules={[{ validator: validateCredential }]}
          validateTrigger={[]}
        >
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="winsphere"
            credentialHelp={resolveCredentialHelp(modelItem, t)}
            credentialSchema={credentialSchema}
            editMode={Boolean(editId)}
            maxCount={1}
            allowAdd={false}
            allowRemove={false}
            showCount={false}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default WinSphereTask;
