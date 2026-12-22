'use client';

import React, { useEffect } from 'react';
import { Form, Spin } from 'antd';

import { HOST_FORM_INITIAL_VALUES } from '@/app/cmdb/constants/professCollection';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import type { CollectTask } from '@/app/cmdb/types/autoDiscovery';
import { useTranslation } from '@/utils/i18n';

import { normalizeCredentialPool } from '../hooks/formatTaskValues';
import { getCleanupFormValues } from '../hooks/useTaskForm';
import { formatRangeOrAssets, initializeRangeTask } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { resolveCredentialHelp } from './credentialHelp';
import CredentialPoolEditor from './credentialPoolEditor';
import {
  buildRedfishCredential,
  createRedfishCredential,
  restoreRedfishCredential,
} from './redfishCredential';

const REDFISH_FORM_INITIAL_VALUES = {
  ...HOST_FORM_INITIAL_VALUES,
  credentialPool: [createRedfishCredential()],
};

const RedfishTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;

  const task = useCollectionTask(props, {
    initialValues: REDFISH_FORM_INITIAL_VALUES,
    formatValues: (values, baseData) => {
      return {
        ...baseData,
        ...formatRangeOrAssets(baseRef.current, values),
        params: {
          ...(baseData.params || {}),
          collection_protocol: 'redfish',
        },
        credential: normalizeCredentialPool(values.credentialPool).map(
          buildRedfishCredential,
        ),
      };
    },
  });
  const { baseRef } = task;

  const buildFormValues = (values: CollectTask, isCopy: boolean, ipRange?: string[]) => ({
    ipRange,
    ...getCleanupFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    credentialPool: (normalizeCredentialPool(values.credential).length
      ? normalizeCredentialPool(values.credential)
      : REDFISH_FORM_INITIAL_VALUES.credentialPool
    ).map((item) => restoreRedfishCredential(item, isCopy)),
    accessPointId: values.access_point?.[0]?.id,
  });

  useEffect(() => {
    initializeRangeTask(task, copyTaskData, REDFISH_FORM_INITIAL_VALUES, buildFormValues);
  }, [modelId, copyTaskData, editId]);

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={t('Collection.chooseAsset')}
      >
        <Form.Item name="credentialPool">
          <CredentialPoolEditor
            vaultCategory={modelItem.credential_category}
            vaultTypeKeys={modelItem.credential_type_keys}
            credentialShape="redfish"
            credentialHelp={resolveCredentialHelp(modelItem, t)}
            editMode={Boolean(editId)}
          />
        </Form.Item>
      </CollectionTaskForm>
    </Spin>
  );
};

export default RedfishTask;
