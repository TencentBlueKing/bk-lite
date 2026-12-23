'use client';

import { renderConfirmCancel } from '@/components/form-feedback-footer';
import GroupTreeSelector from '@/components/group-tree-select';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import { Form, Input, message } from 'antd';
import type { FormInstance } from 'antd';
import { cloneDeep } from 'lodash';
import React, { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';

interface InstanceSource {
  organization?: (string | number)[];
  instance_name?: string;
  name?: string;
  instance_id?: string;
  id?: React.Key;
  keys?: React.Key[];
}

interface EditConfig {
  title: string;
  type: string;
  form: InstanceSource;
}

interface EditValues {
  name: string;
  organizations: (string | number)[];
}

interface InstanceEditRef {
  showModal: (config: EditConfig) => void;
}

interface Props {
  onSuccess: () => void;
  nameField: 'instance_name' | 'name';
  nameLabel: string;
  groupLabel: string;
  submitEdit: (source: InstanceSource, values: EditValues) => Promise<unknown>;
  setInstancesGroup: (data: { instance_ids: React.Key[]; organizations: React.Key[] }) => Promise<unknown>;
  onError?: (error: unknown) => void;
}

const IntegrationInstanceEditModal = forwardRef<InstanceEditRef, Props>(
  ({ onSuccess, nameField, nameLabel, groupLabel, submitEdit, setInstancesGroup, onError }, ref) => {
    const { t } = useTranslation();
    const formRef = useRef<FormInstance<EditValues>>(null);
    const [visible, setVisible] = useState(false);
    const [confirmLoading, setConfirmLoading] = useState(false);
    const [{ title, type, form }, setConfig] = useState<EditConfig>({ title: '', type: '', form: {} });
    const isEdit = type === 'edit';

    useImperativeHandle(ref, () => ({
      showModal: ({ title, form, type }) => {
        setConfig({ title, type, form: cloneDeep(form) });
        setVisible(true);
      },
    }));

    useEffect(() => {
      if (visible) {
        formRef.current?.resetFields();
        formRef.current?.setFieldsValue({
          name: form[nameField],
          organizations: (form.organization || []).map((item) => Number(item)),
        });
      }
    }, [visible, form, nameField]);

    const handleCancel = () => {
      setVisible(false);
    };

    const handleOperate = async (values: EditValues) => {
      try {
        setConfirmLoading(true);
        if (isEdit) {
          await submitEdit(form, values);
        } else {
          await setInstancesGroup({ instance_ids: form.keys!, organizations: values.organizations });
        }
        message.success(t('common.successfullyModified'));
        handleCancel();
        onSuccess();
      } catch (error) {
        if (onError) onError(error);
        else throw error;
      } finally {
        setConfirmLoading(false);
      }
    };

    const handleSubmit = () => {
      formRef.current?.validateFields().then((values) => {
        handleOperate(values);
      });
    };

    return (
      <OperateModal
        width={600}
        title={title}
        visible={visible}
        onCancel={handleCancel}
        footer={renderConfirmCancel(t, handleSubmit, handleCancel, { loading: confirmLoading })}
      >
        <Form ref={formRef} name="basic" layout="vertical">
          {isEdit && (
            <Form.Item<EditValues>
              label={nameLabel}
              name="name"
              rules={[{ required: true, message: t('common.required') }]}
            >
              <Input />
            </Form.Item>
          )}
          <Form.Item<EditValues>
            label={groupLabel}
            name="organizations"
            rules={[{ required: true, message: t('common.required') }]}
          >
            <GroupTreeSelector />
          </Form.Item>
        </Form>
      </OperateModal>
    );
  }
);

IntegrationInstanceEditModal.displayName = 'IntegrationInstanceEditModal';
export default IntegrationInstanceEditModal;
