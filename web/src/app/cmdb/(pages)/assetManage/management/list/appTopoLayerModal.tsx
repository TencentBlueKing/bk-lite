import React, { forwardRef, useImperativeHandle, useState } from 'react';
import { Button, ColorPicker, Empty, Input, Modal, Spin, Tag, Tooltip, message } from 'antd';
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

const DEFAULT_LAYER_COLOR = '#1677ff';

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
  const [saving, setSaving] = useState(false);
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

  const withSaving = async (task: () => Promise<void>) => {
    if (saving) return;
    setSaving(true);
    try {
      await task();
    } finally {
      setSaving(false);
    }
  };

  const handleAdd = () =>
    withSaving(async () => {
      await createAppTopoLayer({ name: `${t('AppTopoLayer.defaultName')}${layers.length + 1}`, color: DEFAULT_LAYER_COLOR });
      await load();
      onSuccess?.();
    });

  const persistName = async (layer: AppTopoLayerItem, value: string) => {
    const name = value.trim();
    if (!name || name === layer.name) return;
    await withSaving(async () => {
      await updateAppTopoLayer(layer.layer_id, { name });
      await load();
      onSuccess?.();
    });
  };

  const persistColor = (layer: AppTopoLayerItem, value: string) => {
    if (!value || value === layer.color) return;
    void withSaving(async () => {
      await updateAppTopoLayer(layer.layer_id, { color: value });
      await load();
      onSuccess?.();
    });
  };

  const move = (index: number, dir: -1 | 1) =>
    withSaving(async () => {
      const next = index + dir;
      if (next < 0 || next >= layers.length) return;
      const arr = [...layers];
      [arr[index], arr[next]] = [arr[next], arr[index]];
      await reorderAppTopoLayers(arr.map((item) => item.layer_id));
      await load();
      onSuccess?.();
    });

  const handleDelete = (layer: AppTopoLayerItem) => {
    Modal.confirm({
      title: t('common.delConfirm'),
      content: t('AppTopoLayer.deleteConfirm'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk: () =>
        withSaving(async () => {
          try {
            await deleteAppTopoLayer(layer.layer_id);
            await load();
            onSuccess?.();
          } catch (error: unknown) {
            const err = error as { response?: { data?: { message?: string } }; message?: string };
            message.error(err?.response?.data?.message || err?.message || '');
          }
        }),
    });
  };

  return (
    <OperateModal
      width={640}
      title={<span className="whitespace-nowrap">{t('AppTopoLayer.title')}</span>}
      visible={visible}
      onCancel={() => setVisible(false)}
      footer={<Button onClick={() => setVisible(false)}>{t('common.close')}</Button>}
    >
      <p className="mb-3 text-sm text-[var(--color-text-3)]">{t('AppTopoLayer.description')}</p>
      <Spin spinning={loading}>
        {layers.length === 0 && !loading ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('common.noData')} />
        ) : (
          <div className="flex flex-col gap-2">
            {layers.map((layer, index) => (
              <div
                key={layer.layer_id}
                className="flex items-center gap-2 rounded-md border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2"
              >
                <span className="w-5 shrink-0 text-center text-[var(--color-text-tertiary)]">{index + 1}</span>
                <ColorPicker
                  size="small"
                  value={layer.color || DEFAULT_LAYER_COLOR}
                  onChangeComplete={(color) => persistColor(layer, color.toHexString().toUpperCase())}
                />
                <Input
                  className="flex-1"
                  defaultValue={layer.name}
                  maxLength={128}
                  onBlur={(e) => persistName(layer, e.target.value)}
                />
                {layer.is_builtin && <Tag color="blue">{t('AppTopoLayer.builtin')}</Tag>}
                <Tooltip title={t('AppTopoLayer.moveUp')}>
                  <Button
                    type="text"
                    size="small"
                    icon={<ArrowUpOutlined />}
                    disabled={index === 0 || saving}
                    onClick={() => move(index, -1)}
                  />
                </Tooltip>
                <Tooltip title={t('AppTopoLayer.moveDown')}>
                  <Button
                    type="text"
                    size="small"
                    icon={<ArrowDownOutlined />}
                    disabled={index === layers.length - 1 || saving}
                    onClick={() => move(index, 1)}
                  />
                </Tooltip>
                {!layer.is_builtin && (
                  <Tooltip title={t('AppTopoLayer.delete')}>
                    <Button
                      type="link"
                      danger
                      size="small"
                      icon={<DeleteOutlined />}
                      disabled={saving}
                      onClick={() => handleDelete(layer)}
                    />
                  </Tooltip>
                )}
              </div>
            ))}
            <Button type="dashed" icon={<PlusOutlined />} block loading={saving} onClick={handleAdd}>
              {t('AppTopoLayer.add')}
            </Button>
          </div>
        )}
      </Spin>
    </OperateModal>
  );
});

AppTopoLayerModal.displayName = 'AppTopoLayerModal';
export default AppTopoLayerModal;