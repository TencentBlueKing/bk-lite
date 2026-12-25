'use client';

import React, { useEffect } from 'react';
import { formatRangeOrAssets, initializeRangeTask, restoreTaskFields } from '../hooks/taskTargets';
import CollectionTaskForm, { CredentialPoolField, type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { useTranslation } from '@/utils/i18n';
import { CollectTask } from '@/app/cmdb/types/autoDiscovery';
import {
  HOST_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { buildCredentialPool, normalizeCredentialPool, trimFormString } from '../hooks/formatTaskValues';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import { resolveCredentialHelp } from './credentialHelp';

const IPMI_FORM_INITIAL_VALUES = {
  ...HOST_FORM_INITIAL_VALUES,
  credentialPool: [{ port: '623', privilege: 'administrator' }],
};

const IPMITask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;

  const task = useCollectionTask(props, {
    initialValues: IPMI_FORM_INITIAL_VALUES,
    formatValues: (values, baseData) => {
      return {
        ...baseData,
        ...formatRangeOrAssets(baseRef.current, values),
        params: {
          ...(baseData.params || {}),
          collection_protocol: 'ipmi',
        },
        // 注意：这里仍然写回现有 physcial_server 模型，但凭据语义已经变成 IPMI/BMC 登录信息。
        credential: buildCredentialPool(values.credentialPool, (item) => ({
          username: trimFormString(item.username),
          password: trimFormString(item.password),
          port: item.port,
          privilege: item.privilege,
        })),
      };
    },
  });
  const { baseRef } = task;

  const buildFormValues = (values: CollectTask, isCopy: boolean, ipRange?: string[]) => ({
    ipRange,
    ...restoreTaskFields(values, isCopy),
    credentialPool: (normalizeCredentialPool(values.credential).length
      ? normalizeCredentialPool(values.credential)
      : IPMI_FORM_INITIAL_VALUES.credentialPool
    ).map((item) => ({
      ...item,
      username: item.username || item.user,
      password: isCopy ? '' : PASSWORD_PLACEHOLDER,
      port: item.port || '623',
      privilege: item.privilege || 'administrator',
    })),
  });

  useEffect(() => {
    initializeRangeTask(task, copyTaskData, IPMI_FORM_INITIAL_VALUES, buildFormValues);
  }, [modelId, copyTaskData, editId]);

  return (
    <CollectionTaskForm
      task={task}
      instPlaceholder={`${t('Collection.chooseAsset')}`}
    >
      <CredentialPoolField
        task={task}
        credentialShape="ipmi"
        credentialHelp={resolveCredentialHelp(modelItem, t)}
      />
    </CollectionTaskForm>
  );
};

export default IPMITask;
