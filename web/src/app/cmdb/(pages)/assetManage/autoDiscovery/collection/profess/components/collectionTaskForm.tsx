import React, { useRef } from 'react';
import { Form } from 'antd';
import type { ModelItem, TreeNode } from '@/app/cmdb/types/autoDiscovery';
import { useTranslation } from '@/utils/i18n';
import { formatTaskValues } from '../hooks/formatTaskValues';
import { useCollectionFormLayout } from '../hooks/useCollectionFormLayout';
import { useTaskForm, type UseTaskFormProps } from '../hooks/useTaskForm';
import BaseTaskForm, { type BaseTaskRef } from './baseTask';

export interface CollectionTaskProps {
  onClose: () => void;
  onSuccess?: () => void;
  selectedNode: TreeNode;
  modelItem: ModelItem;
  editId?: number | null;
}

interface TaskFields extends Pick<UseTaskFormProps, 'initialValues' | 'afterSubmitSuccess'> {
  formatValues: (values: Record<string, any>, baseData: ReturnType<typeof formatTaskValues>) => Record<string, unknown>;
}

export function useCollectionTask(
  { modelItem, selectedNode, onClose, onSuccess, editId }: CollectionTaskProps,
  { initialValues, formatValues, afterSubmitSuccess }: TaskFields,
) {
  const baseRef = useRef<BaseTaskRef>(null!);
  const task = useTaskForm({
    editId,
    onClose,
    onSuccess,
    initialValues,
    afterSubmitSuccess,
    formatValues: (values) => formatValues(values, formatTaskValues({
      values,
      baseRef,
      modelItem,
      formatCycleValue: task.formatCycleValue,
    })),
  });
  return { ...task, baseRef, editId, modelItem, nodeId: selectedNode.id, onClose };
}

type TaskFormProps = Omit<
  React.ComponentPropsWithoutRef<typeof BaseTaskForm>,
  'nodeId' | 'modelItem' | 'onClose' | 'submitLoading'
> & {
  task: ReturnType<typeof useCollectionTask>;
  onFinish?: (values: Record<string, any>) => void;
};

export default function CollectionTaskForm({ task, onFinish, ...fields }: TaskFormProps) {
  const { t } = useTranslation();
  const layout = useCollectionFormLayout();
  return (
    <Form
      {...layout}
      form={task.form}
      onFinish={onFinish ?? task.onFinish}
      initialValues={task.initialValues}
    >
      <BaseTaskForm
        ref={task.baseRef}
        nodeId={task.nodeId}
        modelItem={task.modelItem}
        onClose={task.onClose}
        submitLoading={task.submitLoading}
        timeoutProps={{ min: 1, addonAfter: t('Collection.k8sTask.second') }}
        {...fields}
      />
    </Form>
  );
}
