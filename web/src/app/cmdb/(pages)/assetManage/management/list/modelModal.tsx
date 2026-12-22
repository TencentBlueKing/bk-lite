'use client';

import React, { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Form, message, Radio, type FormInstance } from 'antd';
import type { ModelConfig, ModelItem } from '@/app/cmdb/types/assetManage';
import { deepClone } from '@/app/cmdb/utils/common';
import { useTranslation } from '@/utils/i18n';
import { useModelApi } from '@/app/cmdb/api';
import { useUserInfoContext } from '@/context/userInfo';
import ModelFormModal, { type ModelFields, type ModelModalProps } from './modelFormModal';

const APP_TOPO_LAYER_RADIO_CLASS = '!me-0 flex min-h-8 min-w-0 items-center';

export interface ModelModalRef {
  showModal: (info: ModelConfig) => void;
}

const ModelModal = forwardRef<ModelModalRef, ModelModalProps>(
  ({ onSuccess, modelGroupList }, ref) => {
    const { createModel, updateModel } = useModelApi();
    const { selectedGroup } = useUserInfoContext();
    const { t } = useTranslation();
    const formRef = useRef<FormInstance>(null);
    const [visible, setVisible] = useState(false);
    const [dialog, setDialog] = useState<ModelConfig>({
      type: '', title: '', subTitle: '', modelForm: {},
    });
    const { type, title, subTitle, modelForm = {} } = dialog;

    useImperativeHandle(ref, () => ({
      showModal: (info) => {
        setDialog({ ...info, modelForm: info.modelForm || {} });
        setVisible(true);
      },
    }));

    useEffect(() => {
      if (!visible) return;
      formRef.current?.resetFields();
      const formData = { ...modelForm };
      if (formData.group && !Array.isArray(formData.group)) {
        formData.group = [formData.group];
      }
      if (type === 'add' && !formData.app_topo_layer) {
        formData.app_topo_layer = 'none';
      }
      formRef.current?.setFieldsValue(formData);
      if (type === 'add' && selectedGroup && !formData.group) {
        formRef.current?.setFieldValue('group', [selectedGroup.id]);
      }
    }, [visible, modelForm]);

    const saveModel = async (fields: ModelFields, icn: string) => {
      const params = { ...fields, icn };
      const msg = t(type === 'add' ? 'successfullyAdded' : 'successfullyModified');
      if (type === 'add') {
        await createModel(deepClone(params));
      } else {
        await updateModel(modelForm.model_id!, {
          classification_id: params.classification_id,
          model_name: params.model_name,
          icn: params.icn,
          group: Array.isArray(params.group) ? params.group : [params.group],
          app_topo_layer: params.app_topo_layer,
        });
      }
      message.success(msg);
      setVisible(false);
      onSuccess(params);
    };

    return (
      <ModelFormModal
        formRef={formRef}
        title={title}
        subTitle={subTitle}
        visible={visible}
        type={type}
        source={modelForm}
        groups={modelGroupList}
        onCancel={() => setVisible(false)}
        onSubmit={saveModel}
      >
        <Form.Item<ModelItem>
          label={t('Model.appTopoLayer')}
          name="app_topo_layer"
          rules={[{ required: true, message: t('required') }]}
        >
          <Radio.Group className="!grid w-full grid-cols-2 gap-x-8 gap-y-3">
            <Radio value="system" className={APP_TOPO_LAYER_RADIO_CLASS}>
              {t('Model.appTopoLayerSystem')}
            </Radio>
            <Radio value="service" className={APP_TOPO_LAYER_RADIO_CLASS}>
              {t('Model.appTopoLayerService')}
            </Radio>
            <Radio value="host" className={APP_TOPO_LAYER_RADIO_CLASS}>
              {t('Model.appTopoLayerHost')}
            </Radio>
            <Radio value="appService" className={APP_TOPO_LAYER_RADIO_CLASS}>
              {t('Model.appTopoLayerAppService')}
            </Radio>
            <Radio
              value="infrastructure"
              className={APP_TOPO_LAYER_RADIO_CLASS}
            >
              {t('Model.appTopoLayerInfrastructure')}
            </Radio>
            <Radio value="none" className={APP_TOPO_LAYER_RADIO_CLASS}>
              {t('Model.appTopoLayerNone')}
            </Radio>
          </Radio.Group>
        </Form.Item>
      </ModelFormModal>
    );
  }
);
ModelModal.displayName = 'ModelModal';
export default ModelModal;
