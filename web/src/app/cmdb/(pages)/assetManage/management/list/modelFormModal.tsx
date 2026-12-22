import React, { useEffect, useRef, useState } from 'react';
import { Button, Form, Input, Select, type FormInstance } from 'antd';
import GroupTreeSelector from '@/components/group-tree-select';
import OperateModal from '@/components/operate-modal';
import ModelIcon from '@/app/cmdb/components/model-icon';
import type { ClassificationItem, ModelItem } from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import SelectIcon, { type SelectIconRef } from '@/components/model-icons/selectIcon';

export interface ModelModalProps {
  onSuccess: (info?: unknown) => void;
  modelGroupList: ClassificationItem[];
}

export interface ModelFields {
  classification_id: string;
  group: number | number[];
  model_id: string;
  model_name: string;
  app_topo_layer?: ModelItem['app_topo_layer'];
  copy_mode?: string[];
}

interface Props extends React.PropsWithChildren {
  formRef: React.RefObject<FormInstance | null>;
  visible: boolean;
  title: string;
  subTitle?: string;
  type: string;
  source: Partial<ModelItem>;
  groups: ClassificationItem[];
  onCancel: () => void;
  onSubmit: (fields: ModelFields, icon: string) => Promise<void>;
}

export default function ModelFormModal({
  formRef, visible, title, subTitle, type, source, groups, onCancel, onSubmit, children,
}: Props) {
  const { t } = useTranslation();
  const selectIconRef = useRef<SelectIconRef>(null);
  const [selectedIcon, setSelectedIcon] = useState<string>();
  const [saving, setSaving] = useState(false);
  const copy = type === 'copy';
  const edit = type === 'edit';
  const required = { required: true, message: t('required') };

  useEffect(() => {
    if (visible) setSelectedIcon(undefined);
  }, [visible, source]);

  // 原图可由模型 ID 推断，提交和选择器另有默认图标。
  const icon = selectedIcon ?? (source.icn || 'icon-cc-host');
  const previewSource = type === 'add' && selectedIcon === undefined ? undefined : source;
  const submit = () => {
    formRef.current?.validateFields().then(async (values: ModelFields) => {
      try {
        setSaving(true);
        await onSubmit(values, icon);
      } catch (error) {
        console.log(error);
      } finally {
        setSaving(false);
      }
    });
  };

  const cancelButton = <Button onClick={onCancel}>{t('common.cancel')}</Button>;
  const confirmButton = (
    <Button
      type="primary"
      className={copy ? 'ml-[10px]' : undefined}
      loading={saving}
      onClick={submit}
    >
      {t('common.confirm')}
    </Button>
  );

  return (
    <div>
      <OperateModal
        title={title}
        subTitle={subTitle}
        visible={visible}
        onCancel={onCancel}
        footer={copy ? (
          <div>{cancelButton}{confirmButton}</div>
        ) : (
          <div className="flex justify-end gap-2">{confirmButton}{cancelButton}</div>
        )}
      >
        <div className="flex items-center justify-center flex-col">
          <div
            className="flex items-center justify-center w-[80px] h-[80px] rounded-full border-solid border-[1px] border-[var(--color-border)] cursor-pointer"
            onClick={() => selectIconRef.current?.showModal({
              title: t('Model.selectIcon'),
              defaultIcon: icon,
            })}
          >
            <ModelIcon
              icon={selectedIcon ?? previewSource?.icn}
              modelId={previewSource?.model_id}
              className="block w-auto h-10"
              alt={t('picture')}
              width={60}
              height={60}
            />
          </div>
          <span className="text-[var(--color-text-3)] mt-[10px] mb-[20px]">
            {t('Model.selectIcon')}
          </span>
        </div>
        <Form ref={formRef} name={copy ? 'copy_model_form' : 'basic'} layout="vertical">
          <Form.Item label={t('Model.modelGroup')} name="classification_id" rules={[required]}>
            <Select disabled={edit} placeholder={t('common.selectTip')}>
              {groups.map(({ classification_id, classification_name }) => (
                <Select.Option value={classification_id} key={classification_id}>
                  {classification_name}
                </Select.Option>
              ))}
            </Select>
          </Form.Item>
          <Form.Item label={t('organization')} name="group" rules={[required]}>
            <GroupTreeSelector placeholder={t('common.selectTip')} />
          </Form.Item>
          <Form.Item
            label={t('id')}
            name="model_id"
            rules={copy ? [required] : [
              required,
              { pattern: /^[A-Za-z][A-Za-z0-9_]*$/, message: t('Model.attrIdPattern') },
            ]}
          >
            <Input disabled={edit} placeholder={t('common.inputTip')} />
          </Form.Item>
          <Form.Item label={t('name')} name="model_name" rules={[required]}>
            <Input placeholder={t('common.inputTip')} />
          </Form.Item>
          {children}
        </Form>
      </OperateModal>
      <SelectIcon ref={selectIconRef} onSelect={setSelectedIcon} />
    </div>
  );
}
