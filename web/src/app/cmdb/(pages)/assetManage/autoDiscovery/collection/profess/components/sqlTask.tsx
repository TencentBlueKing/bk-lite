'use client';

import React, { useEffect } from 'react';
import { formatRangeOrAssets, initializeRangeTask } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { useTranslation } from '@/utils/i18n';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import {
  SQL_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { buildCredentialPool, normalizeCredentialPool, trimFormString } from '../hooks/formatTaskValues';
import { Form, Spin } from 'antd';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import CredentialPoolEditor from './credentialPoolEditor';
import { resolveCredentialHelp } from './credentialHelp';
import { getCredentialDefaultPort } from './credentialDescriptors';

const SQLTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;
  const isMssql = modelItem.credential_protocol === 'sql_server'
    || modelId === 'mssql';
  const defaultPort = getCredentialDefaultPort(modelItem);
  const extraFields = modelId === 'iris' ? { namespace: 'USER' } : modelId === 'couchbase' ? { bucket: '' } : {};
  const initialFormValues = {
    ...SQL_FORM_INITIAL_VALUES,
    port: defaultPort == null ? '' : String(defaultPort),
    ...(isMssql ? { database: 'master' } : {}),
  };

  const task = useCollectionTask(props, {
    initialValues: initialFormValues,
    formatValues: (values, baseData) => {
      return {
        ...baseData,
        ...formatRangeOrAssets(baseRef.current, values),
        credential: buildCredentialPool(values.credentialPool, (item) => {
          const credential: Record<string, any> = {};
          if (item.credential_id) {
            credential.credential_id = item.credential_id;
          }
          const user = trimFormString(item.user || item.username);
          const password = trimFormString(item.password);
          if (user !== undefined) {
            credential.user = user;
          }
          if (password && password !== PASSWORD_PLACEHOLDER) {
            credential.password = password;
          }
          if (item.port !== undefined && item.port !== null && item.port !== '') {
            credential.port = item.port;
          }
          for (const key of Object.keys(extraFields)) {
            credential[key] = item[key] ?? extraFields[key as keyof typeof extraFields];
          }
          if (isMssql) {
            credential.database = trimFormString(item.database);
          }
          return credential;
        }),
      };
    },
  });
  const { baseRef } = task;

  // 构建表单值，用于复制任务和编辑任务中回填表单数据（true:复制任务，false:编辑任务）
  const buildFormValues = (values: any, isCopy: boolean, ipRange?: string[]) => {
    return {
      credentialPool: normalizeCredentialPool(values.credential).map((item) => ({
        ...extraFields,
        ...item,
        user: item.user || item.username,
        password: isCopy ? '' : PASSWORD_PLACEHOLDER,
      })),
      ipRange,
      ...getCleanupFormValues(values),
      ...values,
      taskName: isCopy ? '' : values.name,
      organization: values.team || [],
      accessPointId: values.access_point?.[0]?.id,
    };
  };

  useEffect(() => {
    initializeRangeTask(task, copyTaskData, {
      ...initialFormValues,
      credentialPool: [{ ...extraFields, port: initialFormValues.port, ...(isMssql ? { database: 'master' } : {}) }],
    }, buildFormValues);
  }, [modelId, copyTaskData, setCopyTaskData]);

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={`${t('Collection.chooseAsset')}`}
      >
        <Form.Item name="credentialPool">
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="sql"
            defaultPort={defaultPort ?? ''}
            collectModelId={modelId}
            editMode={Boolean(editId)}
            showDatabase={isMssql}
            credentialHelp={resolveCredentialHelp(modelItem, t)}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default SQLTask;
