'use client';

import React, { useEffect, useMemo } from 'react';
import { Form, InputNumber, Select } from 'antd';
import dayjs from 'dayjs';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import type { InstallPageBulkBatch } from '@/app/node-manager/types/controller';
import {
  BULK_DEFAULT_EXPIRE_COUNT,
  BULK_DEFAULT_EXPIRE_UNIT,
  BULK_DEFAULT_SUCCESS_COUNT,
  BULK_EXPIRE_UNITS,
  BULK_SUCCESS_COUNT_OPTIONS,
  bulkExpireDays,
  type BulkExpireUnit
} from '../node/controllerInstall/installConfig/bulkInstall';
import { asControllerInstallInstant } from '@/app/node-manager/utils/installerProgress';

export interface AdjustPackageOption {
  id: number;
  version: string;
  os?: string;
  cpu_architecture?: string;
}

interface AdjustBatchModalProps {
  open: boolean;
  batch: InstallPageBulkBatch | null;
  packages: AdjustPackageOption[];
  confirmLoading?: boolean;
  onCancel: () => void;
  onSubmit: (values: {
    expires_in_days: number;
    max_success_count: number;
    package_id: number;
  }) => Promise<void> | void;
}

const AdjustBatchModal: React.FC<AdjustBatchModalProps> = ({
  open,
  batch,
  packages,
  confirmLoading,
  onCancel,
  onSubmit
}) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const [form] = Form.useForm();
  const expireCount = Form.useWatch('expires_count', form);
  const expireUnit = Form.useWatch('expires_unit', form);
  const days = bulkExpireDays(
    Number(expireCount),
    (expireUnit || BULK_DEFAULT_EXPIRE_UNIT) as BulkExpireUnit
  );
  const createdAt = batch ? dayjs(asControllerInstallInstant(batch.created_at)) : null;
  const previewTime =
    createdAt && days != null && createdAt.isValid()
      ? convertToLocalizedTime(createdAt.add(days, 'day').toISOString())
      : '';

  const options = useMemo(() => {
    const operatingSystem = (batch?.os || '').toLowerCase();
    return packages.filter((item) => {
      if ((item.os || '').toLowerCase() !== operatingSystem) {
        return false;
      }
      if (operatingSystem !== 'windows') {
        return true;
      }
      const architecture = item.cpu_architecture || '';
      return architecture === '' || architecture === 'x86_64';
    });
  }, [batch?.os, packages]);

  useEffect(() => {
    if (!open || !batch) {
      return;
    }
    form.setFieldsValue({
      expires_count: BULK_DEFAULT_EXPIRE_COUNT,
      expires_unit: BULK_DEFAULT_EXPIRE_UNIT,
      max_success_count: BULK_SUCCESS_COUNT_OPTIONS.includes(
        batch.max_success_count as (typeof BULK_SUCCESS_COUNT_OPTIONS)[number]
      )
        ? batch.max_success_count
        : BULK_DEFAULT_SUCCESS_COUNT,
      package_id: options.some((item) => item.id === batch.package_version_id)
        ? batch.package_version_id
        : options[0]?.id
    });
  }, [batch, form, open, options]);

  const handleOk = async () => {
    const values = await form.validateFields();
    const expiresInDays = bulkExpireDays(values.expires_count, values.expires_unit);
    if (expiresInDays == null) {
      return;
    }
    await onSubmit({
      expires_in_days: expiresInDays,
      max_success_count: values.max_success_count,
      package_id: values.package_id
    });
  };

  return (
    <OperateModal
      open={open}
      title={t('node-manager.cloudregion.installPage.adjustTitle')}
      confirmLoading={confirmLoading}
      onCancel={onCancel}
      onOk={handleOk}
      okText={t('common.confirm')}
      cancelText={t('common.cancel')}
    >
      <Form form={form} layout="vertical">
        <Form.Item
          label={t('node-manager.cloudregion.node.bulkExpireDays')}
          required
        >
          <div className="flex flex-wrap items-center gap-2">
            <Form.Item
              name="expires_count"
              noStyle
              rules={[{ required: true, message: t('node-manager.cloudregion.node.bulkExpireInvalid') }]}
            >
              <InputNumber min={1} precision={0} className="w-[120px]" />
            </Form.Item>
            <Form.Item name="expires_unit" noStyle>
              <Select
                className="w-[120px]"
                options={BULK_EXPIRE_UNITS.map((unit) => ({
                  value: unit,
                  label: t(
                    unit === 'day'
                      ? 'node-manager.cloudregion.node.bulkExpireUnitDay'
                      : unit === 'month'
                        ? 'node-manager.cloudregion.node.bulkExpireUnitMonth'
                        : 'node-manager.cloudregion.node.bulkExpireUnitYear'
                  )
                }))}
              />
            </Form.Item>
          </div>
          {days != null && previewTime ? (
            <div className="mt-2 text-[13px] text-[var(--color-text-3)]">
              {t('node-manager.cloudregion.node.bulkExpirePreview', '', {
                days,
                time: previewTime
              })}
            </div>
          ) : null}
        </Form.Item>
        <Form.Item
          name="max_success_count"
          label={t('node-manager.cloudregion.installPage.maxSuccess')}
          rules={[{ required: true, message: t('common.required') }]}
        >
          <Select
            className="w-[300px]"
            options={BULK_SUCCESS_COUNT_OPTIONS.map((count) => ({
              value: count,
              label: t('node-manager.cloudregion.node.bulkSuccessCountOption', '', { count })
            }))}
          />
        </Form.Item>
        <Form.Item
          name="package_id"
          label={t('node-manager.cloudregion.installPage.package')}
          rules={[{ required: true, message: t('common.required') }]}
        >
          <Select
            className="w-[300px]"
            options={options.map((item) => ({
              value: item.id,
              label: item.version
            }))}
          />
        </Form.Item>
      </Form>
    </OperateModal>
  );
};

export default AdjustBatchModal;
