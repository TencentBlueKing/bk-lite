'use client';

import React, { useEffect } from 'react';
import { Form, Spin } from 'antd';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import CredentialPoolEditor from './credentialPoolEditor';
import { useTranslation } from '@/utils/i18n';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import {
  HOST_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { normalizeCredentialPool, trimFormString } from '../hooks/formatTaskValues';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import {
  HYPERV_DEFAULT_CREDENTIAL,
  buildHypervFormValues,
  buildHypervSubmitPayload,
} from '../utils/hypervTask';

const HYPERV_FORM_INITIAL_VALUES = {
  ...HOST_FORM_INITIAL_VALUES,
  timeout: 180,
};

const HypervTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;

  const task = useCollectionTask(props, {
    initialValues: HYPERV_FORM_INITIAL_VALUES,
    formatValues: (values, baseData) => {
      const collectType = baseRef.current?.collectionType || 'ip';
      const ipRange = values.ipRange?.length ? values.ipRange : [];
      const selectedData = baseRef.current?.selectedData;
      let instanceData;
      if (collectType === 'ip') {
        instanceData = {
          ip_range: ipRange.join('-'),
          instances: [],
        };
      } else {
        instanceData = {
          ip_range: '',
          instances: (selectedData || []).map(({ inst_uuid }) => ({
            inst_uuid,
          })),
        };
      }
      const hypervPayload = buildHypervSubmitPayload({
        credentialPool: values.credentialPool,
      });

      return {
        ...baseData,
        ...instanceData,
        params: {
          ...baseData.params,
          ...hypervPayload.params,
          target_source: collectType,
        },
        credential: hypervPayload.credential,
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean, ipRange?: string[]) => ({
    ipRange,
    ...getCleanupFormValues(values),
    ...values,
    ...buildHypervFormValues(values, isCopy),
  });

  useEffect(() => {
    const initForm = async () => {
      if (copyTaskData || editId) {
        const values = copyTaskData || (await fetchTaskDetail(editId as number));
        const ipRange = values.ip_range?.split('-');
        if (values.ip_range?.length) {
          baseRef.current?.initCollectionType(ipRange, 'ip');
        } else if (
          values.params?.target_source === 'host' ||
          values.instances?.length
        ) {
          baseRef.current?.initCollectionType(values.instances, 'host');
        } else {
          baseRef.current?.initCollectionType([], 'ip');
        }
        form.setFieldsValue(buildFormValues(values, Boolean(copyTaskData), ipRange));
        return;
      }
      form.setFieldsValue({
        ...HYPERV_FORM_INITIAL_VALUES,
        credentialPool: [{ ...HYPERV_DEFAULT_CREDENTIAL }],
      });
    };
    initForm();
  }, [modelId, copyTaskData, setCopyTaskData]);

  const validateCredentialPool = (_: unknown, value?: any[]) => {
    const credentialValue = normalizeCredentialPool(value)[0] || {};
    if (
      credentialValue.credential_source === 'vault' &&
      !credentialValue.vault_credential_id
    ) {
      return Promise.reject(new Error('请选择已有凭据'));
    }
    if (
      credentialValue.credential_source !== 'vault' &&
      !trimFormString(credentialValue.username)
    ) {
      return Promise.reject(new Error(`${t('common.inputMsg')}${t('user', '用户')}`));
    }
    if (
      credentialValue.credential_source !== 'vault' &&
      !trimFormString(credentialValue.password)
    ) {
      return Promise.reject(
        new Error(`${t('common.inputMsg')}${t('password', '密码')}`)
      );
    }
    if (
      credentialValue.credential_source !== 'vault' &&
      !editId &&
      credentialValue.password === PASSWORD_PLACEHOLDER
    ) {
      return Promise.reject(
        new Error(`${t('common.inputMsg')}${t('password', '密码')}`)
      );
    }
    if (!credentialValue.port) {
      return Promise.reject(
        new Error(`${t('common.inputMsg')}${t('Collection.port', '端口')}`)
      );
    }
    return Promise.resolve();
  };

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={t('Collection.chooseHost')}
      >
        <Form.Item
          name="credentialPool"
          rules={[{ validator: validateCredentialPool }]}
          validateTrigger={[]}
        >
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="winrm"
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

export default HypervTask;
