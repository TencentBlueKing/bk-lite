'use client';

import React, { useEffect } from 'react';

import { HOST_FORM_INITIAL_VALUES } from '@/app/cmdb/constants/professCollection';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import type { CollectTask } from '@/app/cmdb/types/autoDiscovery';
import { useTranslation } from '@/utils/i18n';

import { normalizeCredentialPool } from '../hooks/formatTaskValues';
import { formatRangeOrAssets, initializeRangeTask, restoreTaskFields } from '../hooks/taskTargets';
import CollectionTaskForm, { CredentialPoolField, type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { resolveCredentialHelp } from './credentialHelp';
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
    ...restoreTaskFields(values, isCopy),
    credentialPool: (normalizeCredentialPool(values.credential).length
      ? normalizeCredentialPool(values.credential)
      : REDFISH_FORM_INITIAL_VALUES.credentialPool
    ).map((item) => restoreRedfishCredential(item, isCopy)),
  });

  useEffect(() => {
    initializeRangeTask(task, copyTaskData, REDFISH_FORM_INITIAL_VALUES, buildFormValues);
  }, [modelId, copyTaskData, editId]);

  return (
    <CollectionTaskForm
      task={task}
      instPlaceholder={t('Collection.chooseAsset')}
    >
      <CredentialPoolField
        task={task}
        credentialShape="redfish"
        credentialHelp={resolveCredentialHelp(modelItem, t)}
      />
    </CollectionTaskForm>
  );
};

export default RedfishTask;
