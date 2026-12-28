import React, { useRef } from 'react';
import { Form, Spin } from 'antd';
import type { ModelItem, TreeNode } from '@/app/cmdb/types/autoDiscovery';
import { useTranslation } from '@/utils/i18n';
import { formatTaskValues } from '../hooks/formatTaskValues';
import { useCollectionFormLayout } from '../hooks/useCollectionFormLayout';
import { useTaskForm, type UseTaskFormProps } from '../hooks/useTaskForm';
import BaseTaskForm, { type BaseTaskRef } from './baseTask';
import CredentialPoolEditor, { type CredentialPoolEditorProps } from './credentialPoolEditor';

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
  withLoading?: boolean;
};

export default function CollectionTaskForm({ task, onFinish, withLoading = true, ...fields }: TaskFormProps) {
  const { t } = useTranslation();
  const layout = useCollectionFormLayout();
  const form = (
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
  return withLoading ? <Spin spinning={task.loading}>{form}</Spin> : form;
}

export function CredentialPoolField({
  task: { modelItem, editId }, single, formItemRules, ...editorProps
}: Omit<CredentialPoolEditorProps, 'value' | 'onChange' | 'editMode' | 'maxCount' | 'allowAdd' | 'allowRemove' | 'showCount'> & {
  task: TaskFormProps['task'];
  single?: boolean;
  formItemRules?: React.ComponentProps<typeof Form.Item>['rules'];
}) {
  return (
    <Form.Item name="credentialPool" {...(formItemRules ? { rules: formItemRules, validateTrigger: [] } : {})}>
      <CredentialPoolEditor
        vaultCategory={modelItem.credential_category}
        vaultTypeKeys={modelItem.credential_type_keys}
        editMode={Boolean(editId)}
        {...(single ? { maxCount: 1, allowAdd: false, allowRemove: false, showCount: false } : {})}
        {...editorProps}
      />
    </Form.Item>
  );
}
