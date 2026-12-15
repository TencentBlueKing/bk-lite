import React, { forwardRef, useImperativeHandle, useState } from 'react';
import { Button, Input, Modal, Spin, Tag, message } from 'antd';
import { PlusOutlined, DeleteOutlined, ArrowUpOutlined, ArrowDownOutlined } from '@ant-design/icons';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import { useModelApi } from '@/app/cmdb/api';
import type { AppTopoLayerItem } from '@/app/cmdb/types/assetManage';

export interface AppTopoLayerModalRef {
  showModal: () => void;
}

interface Props {
  onSuccess?: () => void;
}

const AppTopoLayerModal = forwardRef<AppTopoLayerModalRef, Props>(({ onSuccess }, ref) => {
  const { t } = useTranslation();
  const {
    getAppTopoLayers,
    createAppTopoLayer,
    updateAppTopoLayer,
    deleteAppTopoLayer,
    reorderAppTopoLayers,
  } = useModelApi();
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(false);
  const [layers, setLayers] = useState<AppTopoLayerItem[]>([]);

  const load = async () => {
    setLoading(true);
    try {
      const res = await getAppTopoLayers();
      setLayers(res || []);
    } finally {
      setLoading(false);
    }
  };

  useImperativeHandle(ref, () => ({
    showModal: () => {
      setVisible(true);
      load();
    },
  }));

  const handleAdd = async () => {
    await createAppTopoLayer({ name: `${t('AppTopoLayer.defaultName')}${layers.length + 1}`, color: '#1677ff' });
    await load();
    onSuccess?.();
  };

  const persistName = async (layer: AppTopoLayerItem, value: string) => {
    const name = value.trim();
    if (!name || name === layer.name) return;
    await updateAppTopoLayer(layer.layer_id, { name });
    await load();
    onSuccess?.();
  };

  const persistColor = async (layer: AppTopoLayerItem, value: string) => {
    if (value === layer.color) return;
    await updateAppTopoLayer(layer.layer_id, { color: value });
    await load();
    onSuccess?.();
  };

  const move = async (index: number, dir: -1 | 1) => {
    const next = index + dir;
    if (next < 0 || next >= layers.length) return;
    const arr = [...layers];
    [arr[index], arr[next]] = [arr[next], arr[index]];
    await reorderAppTopoLayers(arr.map((item) => item.layer_id));
    await load();
    onSuccess?.();
  };

  const handleDelete = (layer: AppTopoLayerItem) => {
    Modal.confirm({
      title: t('common.delConfirm'),
      content: t('AppTopoLayer.deleteConfirm'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk: async () => {
        try {
          await deleteAppTopoLayer(layer.layer_id);
          await load();
          onSuccess?.();
        } catch (error: unknown) {
          const err = error as { response?: { data?: { message?: string } }; message?: string };
          message.error(err?.response?.data?.message || err?.message || '');
        }
      },
    });
  };

  return (
    <OperateModal
      width={640}
      title={t('AppTopoLayer.title')}
      subTitle={t('AppTopoLayer.description')}
      visible={visible}
      onCancel={() => setVisible(false)}
      footer={<Button onClick={() => setVisible(false)}>{t('common.close')}</Button>}
    >
      <Spin spinning={loading}>
        <div className="space-y-2">
          {layers.map((layer, index) => (
            <div
              key={layer.layer_id}
              className="flex items-center gap-2 rounded border border-[var(--color-border)] px-3 py-2"
            >
              <span className="w-[28px] text-[var(--color-text-tertiary)]">{index + 1}</span>
              <Input
                className="flex-1"
                defaultValue={layer.name}
                onBlur={(e) => persistName(layer, e.target.value)}
              />
              <input
                type="color"
                aria-label={t('AppTopoLayer.color')}
                className="h-8 w-10 cursor-pointer rounded border border-[var(--color-border)] bg-transparent"
                defaultValue={layer.color || '#1677ff'}
                onBlur={(e) => persistColor(layer, e.target.value)}
              />
              {layer.is_builtin && <Tag color="blue">{t('AppTopoLayer.builtin')}</Tag>}
              <Button size="small" icon={<ArrowUpOutlined />} disabled={index === 0} onClick={() => move(index, -1)} />
              <Button
                size="small"
                icon={<ArrowDownOutlined />}
                disabled={index === layers.length - 1}
                onClick={() => move(index, 1)}
              />
              {!layer.is_builtin && (
                <Button size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(layer)} />
              )}
            </div>
          ))}
          <Button type="dashed" icon={<PlusOutlined />} block onClick={handleAdd}>
            {t('AppTopoLayer.add')}
          </Button>
        </div>
      </Spin>
    </OperateModal>
  );
});

AppTopoLayerModal.displayName = 'AppTopoLayerModal';
export default AppTopoLayerModal;