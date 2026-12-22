'use client';

import React, { useEffect } from 'react';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { useTranslation } from '@/utils/i18n';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import { Form, Spin } from 'antd';

import {
  ENTER_TYPE,
  VM_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { normalizeCredentialPool, trimFormString, withTaskCredentialSource } from '../hooks/formatTaskValues';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import CredentialPoolEditor from './credentialPoolEditor';
import { resolveCredentialHelp } from './credentialHelp';

const VMTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;

  const task = useCollectionTask(props, {
    initialValues: VM_FORM_INITIAL_VALUES,
    formatValues: (values, baseData) => {
      const instance = baseRef.current?.instOptions?.find(
        (item) => item.value === values.instUuid
      );

      const credentialValue = normalizeCredentialPool(values.credentialPool)[0] || {};
      const password = trimFormString(credentialValue.password);

      const credential: any = {
        username: trimFormString(credentialValue.username),
        port: credentialValue.port,
        ssl: credentialValue.ssl,
      };

      if (password && password !== PASSWORD_PLACEHOLDER) {
        credential.password = password;
      }

      return {
        ...baseData,
        instances: instance?.origin && [instance.origin],
        credential: withTaskCredentialSource(credentialValue, credential),
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  // 构建表单值，用于复制任务和编辑任务中回填表单数据（true:复制任务，false:编辑任务）
  const buildFormValues = (values: any, isCopy: boolean) => {
    const credential = normalizeCredentialPool(values.credential)[0] || {};
    return {
      ...getCleanupFormValues(values),
      ...values,
      taskName: isCopy ? '' : values.name,
      enterType:
        values.input_method === 0 ? ENTER_TYPE.AUTOMATIC : ENTER_TYPE.APPROVAL,
      accessPointId: values.access_point?.[0]?.id,
      organization: values.team || [],
      credentialPool: [withTaskCredentialSource(credential, {
        username: credential.username,
        password: isCopy ? '' : PASSWORD_PLACEHOLDER,
        port: credential.port || '443',
        ssl: credential.ssl,
      })],
      instUuid: values.instances?.[0]?.inst_uuid,
    };
  };

  useEffect(() => {
    const initForm = async () => {
      if (copyTaskData) {
        const values = copyTaskData;

        // 复制任务中回填表单数据（此时任务名称和密码为空，需要用户手动输入）
        form.setFieldsValue(buildFormValues(values, true));
      } else if (editId) {
        const values = await fetchTaskDetail(editId);

        // 编辑任务中回填表单数据
        form.setFieldsValue(buildFormValues(values, false));
      } else {
        form.setFieldsValue({
          ...VM_FORM_INITIAL_VALUES,
          credentialPool: [{ port: '443', ssl: false }],
        });
      }
    };
    initForm();
  }, [modelId, copyTaskData, setCopyTaskData]);

  const validateCredentialPool = (_: any, value?: any[]) => {
    const credentialValue = normalizeCredentialPool(value)[0] || {};
    if (credentialValue.credential_source === 'vault' && !credentialValue.vault_credential_id) {
      return Promise.reject(new Error('请选择已有凭据'));
    }
    if (credentialValue.credential_source !== 'vault' && !trimFormString(credentialValue.username)) {
      return Promise.reject(new Error(`${t('common.inputMsg')}${t('Collection.VMTask.username')}`));
    }
    if (credentialValue.credential_source !== 'vault' && !trimFormString(credentialValue.password)) {
      return Promise.reject(new Error(`${t('common.inputMsg')}${t('Collection.VMTask.password')}`));
    }
    if (!credentialValue.port) {
      return Promise.reject(new Error(`${t('common.inputMsg')}${t('Collection.port')}`));
    }
    return Promise.resolve();
  };

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={`${t('common.select')} ${t('Collection.VMTask.chooseVCenter')}`}
      >
        <Form.Item
          name="credentialPool"
          rules={[{ validator: validateCredentialPool }]}
          validateTrigger={[]}
        >
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="vm"
            credentialHelp={resolveCredentialHelp(modelItem, t)}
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

export default VMTask;
