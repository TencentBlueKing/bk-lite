'use client';

import React, { useEffect, useMemo } from 'react';
import { Alert, Spin } from 'antd';
import { useUserInfoContext } from '@/context/userInfo';
import { useTranslation } from '@/utils/i18n';
import { initializeAssetTask } from '../hooks/taskTargets';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { getCleanupFormValues, getCycleFormValues } from '../hooks/useTaskForm';
import { HOST_FORM_INITIAL_VALUES } from '@/app/cmdb/constants/professCollection';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';

const SslCerTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { selectedGroup } = useUserInfoContext();
  const copyTaskData = useAssetManageStore((state) => state.copyTaskData);
  const { model_id: modelId } = modelItem;
  const initialFormValues = useMemo(
    () => ({
      ...HOST_FORM_INITIAL_VALUES,
      organization: selectedGroup ? [Number(selectedGroup.id)] : [],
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
        credential: [],
        task_type: 'protocol',
        driver_type: 'protocol',
      };
    },
  });
  const { form, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean) => ({
    ...HOST_FORM_INITIAL_VALUES,
    ...getCleanupFormValues(values),
    ...getCycleFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    accessPointId: values.access_point?.[0]?.id,
    ip_precheck: Boolean(values.params?.ip_precheck),
  });

  useEffect(() => {
    initializeAssetTask(task, copyTaskData, initialFormValues, buildFormValues);
  }, [modelId, copyTaskData, editId, form, initialFormValues]);

  return (
    <Spin spinning={task.loading}>
      <CollectionTaskForm
        task={task}
        instPlaceholder={t('Collection.chooseAsset')}
        assetOptionLabel={t('Collection.chooseAsset')}
      >
        <Alert
          type="info"
          showIcon
          className="mb-4"
          message="只选已录入的 SSL 证书实例，不能选网段。默认端口 443，无需凭据。"
        />
      </CollectionTaskForm>
    </Spin>
  );
};

export default SslCerTask;
