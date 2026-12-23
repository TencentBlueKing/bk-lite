'use client';

import React, { useEffect, useMemo } from 'react';
import { Alert, Form, Input } from 'antd';
import { useUserInfoContext } from '@/context/userInfo';
import { useTranslation } from '@/utils/i18n';
import { initializeAssetTask, restoreAssetTaskFields } from '../hooks/taskTargets';
import CollectionTaskForm, { CredentialPoolField, type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import {
  CONFIG_FILE_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { buildCredentialPool, normalizeCredentialPool, sshCredential } from '../hooks/formatTaskValues';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import { resolveCredentialHelp } from './credentialHelp';

const MAX_FILE_SIZE_LIMIT = 5 * 1024 * 1024;
const LINUX_FILE_PATH_RE = /^\/(?!.*\/$)(?!.*[*?]).+/;
const WINDOWS_FILE_PATH_RE = /^[A-Za-z]:\\(?!.*[\\/]$)(?!.*[*?]).+/;

const validateConfigFilePath = (_: unknown, value: string) => {
  const normalizedValue = (value || '').trim();
  if (!normalizedValue) {
    return Promise.reject(new Error('请输入配置文件绝对路径'));
  }

  const matchesAbsolutePath =
    LINUX_FILE_PATH_RE.test(normalizedValue) || WINDOWS_FILE_PATH_RE.test(normalizedValue);
  if (!matchesAbsolutePath) {
    return Promise.reject(new Error('请输入完整的配置文件路径，不能填写目录'));
  }

  const pathSegments = normalizedValue.split(/[\\/]/).filter(Boolean);
  const fileName = pathSegments[pathSegments.length - 1] || '';
  if (!fileName || fileName === '.' || fileName === '..') {
    return Promise.reject(new Error('请输入完整的配置文件路径，不能填写目录'));
  }

  return Promise.resolve();
};

const ConfigFileTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { selectedGroup } = useUserInfoContext();
  const copyTaskData = useAssetManageStore((state) => state.copyTaskData);
  const { model_id: modelId } = modelItem;
  const initialFormValues = useMemo(
    () => ({
      ...CONFIG_FILE_FORM_INITIAL_VALUES,
      organization: selectedGroup ? [Number(selectedGroup.id)] : [],
      credentialPool: [{ port: '22' }],
    }),
    [selectedGroup]
  );

  const task = useCollectionTask(props, {
    initialValues: initialFormValues,
    formatValues: (values, baseData) => {
      const selectedData = baseRef.current?.selectedData;

      return {
        ...baseData,
        ip_range: '',
        instances: selectedData || [],
        credential: buildCredentialPool(values.credentialPool, sshCredential),
        params: {
          ...baseData.params,
          config_file_path: values.configFilePath?.trim(),
        },
      };
    },
  });
  const { form, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean) => ({
    ...CONFIG_FILE_FORM_INITIAL_VALUES,
    credentialPool: normalizeCredentialPool(values.credential).map((item) => ({
      ...item,
      password: isCopy ? '' : PASSWORD_PLACEHOLDER,
    })),
    ...restoreAssetTaskFields(values, isCopy),
    configFilePath: values.params?.config_file_path || '',
  });

  useEffect(() => {
    initializeAssetTask(task, copyTaskData, initialFormValues, buildFormValues);
  }, [modelId, copyTaskData, editId, form, initialFormValues]);

  return (
    <CollectionTaskForm
      task={task}
      instPlaceholder={t('Collection.chooseHost')}
      assetOptionLabel={t('Collection.chooseHost')}
    >
      <Alert
        type="info"
        showIcon
        className="mb-4"
        message={`单文件大小上限 ${MAX_FILE_SIZE_LIMIT / 1024 / 1024} MB，由系统在入库时统一限制，仅支持文本文件采集`}
      />

      <Form.Item
        label={t('Collection.configFilePath')}
        name="configFilePath"
        rules={[{ validator: validateConfigFilePath }]}
      >
        <Input
          autoComplete="off"
          placeholder={t('Collection.configFilePathPlaceholder')}
        />
      </Form.Item>

      <CredentialPoolField
        task={task}
        credentialShape="config_file"
        credentialHelp={resolveCredentialHelp(modelItem, t)}
      />
    </CollectionTaskForm>
  );
};

export default ConfigFileTask;
