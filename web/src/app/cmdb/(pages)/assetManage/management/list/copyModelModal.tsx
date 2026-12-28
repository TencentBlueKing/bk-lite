'use client';

import React, { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Checkbox, Form, message, type FormInstance } from 'antd';
import type { ModelItem } from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import { useModelApi } from '@/app/cmdb/api';
import { useScreenAwareRouter } from '@/console-layout';
import ModelFormModal, { type ModelFields, type ModelModalProps } from './modelFormModal';

export interface CopyModelModalRef {
  showModal: (model: ModelItem) => void;
}

const CopyModelModal = forwardRef<CopyModelModalRef, ModelModalProps>(
  ({ onSuccess, modelGroupList }, ref) => {
    const { copyModel } = useModelApi();
    const { t } = useTranslation();
    const router = useScreenAwareRouter();
    const formRef = useRef<FormInstance>(null);
    const [visible, setVisible] = useState(false);
    const [source, setSource] = useState<ModelItem>();

    useImperativeHandle(ref, () => ({
      showModal: (model) => {
        setSource(model);
        setVisible(true);
      },
    }));

    useEffect(() => {
      if (!visible || !source) return;
      formRef.current?.resetFields();
      formRef.current?.setFieldsValue({
        classification_id: source.classification_id,
        group: source.group,
        copy_mode: ['attributes'],
      });
    }, [visible, source]);

    const saveCopy = async (params: ModelFields, icon: string) => {
      const modes = params.copy_mode;
      if (!modes?.length) {
        message.error(t('Model.selectCopyMode'));
        return;
      }
      const response = await copyModel(source!.model_id, {
        new_model_id: params.model_id,
        new_model_name: params.model_name,
        classification_id: params.classification_id,
        group: Array.isArray(params.group) ? params.group : [params.group],
        copy_attributes: modes.includes('attributes'),
        copy_relationships: modes.includes('relationships'),
        icn: icon,
      });
      message.success(t('successfullyAdded'));
      setVisible(false);
      onSuccess(params);

      if (response?.model_id) {
        const query = new URLSearchParams({
          model_id: response.model_id,
          model_name: params.model_name,
          icn: icon,
          classification_id: params.classification_id,
          is_pre: 'false',
        });
        router.push(`/cmdb/assetManage/management/detail/attributes?${query}`);
      }
    };

    return (
      <ModelFormModal
        formRef={formRef}
        title={t('Model.copyModel')}
        visible={visible}
        type="copy"
        source={source || {}}
        groups={modelGroupList}
        onCancel={() => setVisible(false)}
        onSubmit={saveCopy}
      >
        <Form.Item
          label={t('Model.copyMode')}
          name="copy_mode"
          rules={[
            {
              required: true,
              message: t('Model.selectCopyMode'),
            },
          ]}
        >
          <Checkbox.Group>
            <div className="flex gap-[16px]">
              <Checkbox value="attributes">
                {t('Model.attributes')}
              </Checkbox>
              <Checkbox value="relationships">
                {t('Model.relationships')}
              </Checkbox>
            </div>
          </Checkbox.Group>
        </Form.Item>
      </ModelFormModal>
    );
  }
);
CopyModelModal.displayName = 'CopyModelModal';
export default CopyModelModal;
