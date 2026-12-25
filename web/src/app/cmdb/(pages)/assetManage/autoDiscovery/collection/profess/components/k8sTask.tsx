'use client';

import { listCloudRegions } from '@/app/module-link/cloudRegions';
import React, { useEffect, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import CollectionTaskForm, { type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import styles from '../index.module.scss';
import { useTranslation } from '@/utils/i18n';
import { Form, Spin, Select, Input, Alert } from 'antd';
import { getCleanupFormValues, getCycleFormValues } from '../hooks/useTaskForm';
import { K8S_FORM_INITIAL_VALUES } from '@/app/cmdb/constants/professCollection';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import useApiClient from '@/utils/request';
import { K8sTolerationsField } from '@/components/k8s-tolerations';
import { toRequestTolerations, type K8sDaemonSetToleration } from '@/components/k8s-tolerations/tolerations';

const COLLECTOR_CLUSTER_ID_PATTERN = /^[A-Za-z0-9_-]+$/;

interface K8sTaskFormProps extends CollectionTaskProps {
  /**
   * 引导式向导回调：任务保存成功后，由外层接管后续步骤。
   * 返回 true 表示已接管，组件不再触发默认关闭。
   */
  onAfterSave?: (ctx: {
    collector_cluster_id: string;
    cloud_region_id: number | string;
    tolerations?: K8sDaemonSetToleration[] | null;
    values: any;
  }) => boolean | void | Promise<boolean | void>;
}

const K8sTaskForm: React.FC<K8sTaskFormProps> = (props) => {
  const { modelItem, editId, onAfterSave } = props;
  const { t } = useTranslation();
  const { model_id: modelId } = modelItem;
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { get } = useApiClient();
  const [cloudRegions, setCloudRegions] = useState<any[]>([]);

  useCurrentEffect(({ isCurrent }) => {
    (async () => {
      try {
        // 复用 node_mgmt 的云区域接口（CMDB 与 monitor 同一基础设施来源）
        const data = await listCloudRegions(get);
        if (isCurrent()) {
          setCloudRegions(Array.isArray(data) ? data : data?.results || []);
        }
      } catch (e) {
        console.error('Failed to load cloud regions:', e);
      }
    })();
  }, []);

  const task = useCollectionTask(props, {
    initialValues: K8S_FORM_INITIAL_VALUES,
    afterSubmitSuccess: onAfterSave
      ? async ({ values }) => {
        const result = await onAfterSave({
          collector_cluster_id: values.collector_cluster_id,
          cloud_region_id: values.cloud_region_id,
          tolerations: toRequestTolerations(values.tolerations),
          values,
        });
        return result === true;
      }
      : undefined,
    formatValues: (values, baseData) => {
      const instance = baseRef.current?.instOptions?.find(
        (item) => item.value === values.instUuid
      );

      // collector_cluster_id 和 cloud_region_id 写入到 instance + params，
      // 后端 BaseCollect.build_plugin_kwargs() 会优先从 instance 读取。
      const enrichedInstance = instance?.origin
        ? {
          ...instance.origin,
          collector_cluster_id: values.collector_cluster_id,
        }
        : undefined;

      return {
        ...baseData,
        instances: enrichedInstance ? [enrichedInstance] : [],
        input_method: 0,
        ip_range: '',
        params: {
          ...baseData.params,
          collector_cluster_id: values.collector_cluster_id,
          cloud_region_id: values.cloud_region_id,
          tolerations: toRequestTolerations(values.tolerations),
        },
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean) => ({
    ...getCycleFormValues(values),
    ...getCleanupFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    instUuid: values.instances?.[0]?.inst_uuid,
    ip_precheck: Boolean(values.params?.ip_precheck),
    collector_cluster_id:
      values.instances?.[0]?.collector_cluster_id ??
      values.params?.collector_cluster_id ??
      '',
    cloud_region_id: values.params?.cloud_region_id,
    tolerations:
      values.params?.tolerations === undefined
        ? null
        : values.params?.tolerations,
    timeout: values.timeout,
  });

  useEffect(() => {
    const initForm = async () => {
      if (copyTaskData) {
        const values = copyTaskData;
        form.setFieldsValue(buildFormValues(values, true));
      } else if (editId) {
        const values = await fetchTaskDetail(editId);
        form.setFieldsValue(buildFormValues(values, false));
      } else {
        form.setFieldsValue(K8S_FORM_INITIAL_VALUES);
      }
    };
    initForm();
  }, [modelId, copyTaskData, setCopyTaskData]);

  return (
    <Spin spinning={task.loading} wrapperClassName={styles.k8sTaskSpin}>
      <CollectionTaskForm
        withLoading={false}
        task={task}
        instPlaceholder={`${t('common.select')} ${t('Collection.k8sTask.selectK8S')}`}
        submitText={onAfterSave ? `${t('common.next')} →` : undefined}
        showTimeout={false}
        showIpPrecheck={false}
      >
        <Form.Item
          label={t('Collection.k8sTask.collectorClusterId') || 'Cluster ID'}
          name="collector_cluster_id"
          rules={[
            { required: true, message: t('common.required') },
            {
              validator: (_, value) => {
                if (!value) return Promise.resolve();
                return COLLECTOR_CLUSTER_ID_PATTERN.test(value)
                  ? Promise.resolve()
                  : Promise.reject(
                    new Error(
                      t('Collection.k8sTask.collectorClusterIdInvalid') ||
                      'Only English letters, digits, underscores and hyphens are allowed'
                    )
                  );
              },
            },
          ]}
          extra={t('Collection.k8sTask.collectorClusterIdDesc') ||
            'Important: Do not modify after creation, or deployed collectors will fail to match.'}
        >
          <Input placeholder="e.g. prod-cluster-1" />
        </Form.Item>
        <Form.Item
          label={t('Collection.k8sTask.cloudRegion') || 'Cloud Region'}
          name="cloud_region_id"
          rules={[{ required: true, message: t('common.required') }]}
        >
          <Select
            placeholder={t('common.selectTip')}
            options={(cloudRegions || []).map((r: any) => ({
              value: r.id,
              label: r.display_name || r.name,
            }))}
          />
        </Form.Item>
        <Alert
          type="info"
          showIcon
          className="mb-4"
          message={
            t('Collection.k8sTask.singleNodeTaintPrecondition') ||
            'On a single-node cluster that keeps the control-plane taint, central Deployments stay Pending. Administrators should remove that taint. Collector Deployments never receive tolerations.'
          }
        />
        <K8sTolerationsField
          label={t('Collection.k8sTask.taintTolerations') || 'Taint Tolerations'}
          extra={t('Collection.k8sTask.taintTolerationsDesc')}
          fallbackToCode
          t={t}
          prefix="Collection.k8sTask"
        />
      </CollectionTaskForm>
    </Spin>
  );
};

export default K8sTaskForm;
