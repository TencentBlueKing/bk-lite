'use client';

import { renderConfirmCancel } from '@/components/form-feedback-footer';
import React, {
  useState,
  useRef,
  forwardRef,
  useImperativeHandle,
  useEffect,
  useMemo,
} from 'react';
import { Form, message, Input } from 'antd';
import OperateModal from '@/components/operate-modal';
import type { FormInstance } from 'antd';
import useIntegrationApi from '@/app/monitor/api/integration';
import { ModalRef, Organization } from '@/app/monitor/types';
import { InstanceInfo } from '@/app/monitor/types/integration';
import { useTranslation } from '@/utils/i18n';
import GroupTreeSelector from '@/components/group-tree-select';
import { cloneDeep } from 'lodash';

interface ModalProps {
  onSuccess: () => void;
  organizationList: Organization[];
}

const EditInstance = forwardRef<ModalRef, ModalProps>(({ onSuccess }, ref) => {
  const { updateMonitorInstance, setInstancesGroup } = useIntegrationApi();
  const { t } = useTranslation();
  const formRef = useRef<FormInstance>(null);
  const [visible, setVisible] = useState<boolean>(false);
  const [confirmLoading, setConfirmLoading] = useState<boolean>(false);
  const [configForm, setConfigForm] = useState<InstanceInfo>({});
  const [title, setTitle] = useState<string>('');
  const [modalType, setModalType] = useState<string>('');

  const isEdit = useMemo(() => {
    return modalType === 'edit';
  }, [modalType]);

  useImperativeHandle(ref, () => ({
    showModal: ({ title, form, type }) => {
      // 开启弹窗的交互
      setTitle(title);
      setModalType(type);
      setConfigForm(cloneDeep(form));
      setVisible(true);
    },
  }));

  useEffect(() => {
    if (visible) {
      formRef.current?.resetFields();
      formRef.current?.setFieldsValue({
        name: configForm.instance_name,
        organizations: (configForm.organization || []).map((item) =>
          Number(item)
        ),
      });
    }
  }, [visible, configForm]);

  const handleOperate = async (params: any) => {
    try {
      setConfirmLoading(true);
      const request = isEdit ? updateMonitorInstance : setInstancesGroup;
      await request(params);
      message.success(t('common.successfullyModified'));
      handleCancel();
      onSuccess();
    } finally {
      setConfirmLoading(false);
    }
  };

  const handleSubmit = () => {
    formRef.current?.validateFields().then((values) => {
      let params = { ...values, instance_id: configForm.instance_id };
      if (!isEdit) {
        params = {
          instance_ids: configForm.keys,
          organizations: values.organizations,
        };
      }
      handleOperate(params);
    });
  };

  const handleCancel = () => {
    setVisible(false);
  };

  return (
    <>
      <OperateModal
        width={600}
        title={title}
        visible={visible}
        onCancel={handleCancel}
        footer={
          renderConfirmCancel(t, handleSubmit, handleCancel, { loading: confirmLoading })
        }
      >
        <Form ref={formRef} name="basic" layout="vertical">
          {isEdit && (
            <Form.Item<InstanceInfo>
              label={t('monitor.integrations.instanceName')}
              name="name"
              rules={[{ required: true, message: t('common.required') }]}
            >
              <Input />
            </Form.Item>
          )}
          <Form.Item<InstanceInfo>
            label={t('monitor.group')}
            name="organizations"
            rules={[{ required: true, message: t('common.required') }]}
          >
            <GroupTreeSelector />
          </Form.Item>
        </Form>
      </OperateModal>
    </>
  );
});
EditInstance.displayName = 'EditInstance';
export default EditInstance;
