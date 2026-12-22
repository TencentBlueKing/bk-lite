'use client';

import React from 'react';
import { Form, Input, InputNumber, Tag } from 'antd';
import { usePortFingerprintApi } from '@/app/cmdb/api';
import { useTranslation } from '@/utils/i18n';
import FingerprintPage from '../FingerprintPage';

export { getTargetTypeLabel } from '../fingerprintTargets';

export default function PortFingerprintPage() {
  const { t } = useTranslation();
  const {
    getPortFingerprintList,
    createPortFingerprint,
    updatePortFingerprint,
    deletePortFingerprint,
  } = usePortFingerprintApi();

  return (
    <FingerprintPage
      kind="port"
      list={getPortFingerprintList}
      update={updatePortFingerprint}
      remove={deletePortFingerprint}
      create={(values) => createPortFingerprint({
        port: Number(values.port),
        target_type: values.target_type,
        protocol: 'tcp',
      })}
      columns={[
        {
          title: t('OidLibrary.port'),
          dataIndex: 'port',
          key: 'port',
          width: 140,
          render: (port: number) => (
            <span className="font-mono font-medium text-[var(--color-text-1)]">{port}</span>
          ),
        },
        {
          title: t('OidLibrary.protocol'),
          dataIndex: 'protocol',
          key: 'protocol',
          width: 120,
          render: (proto: string) => (
            <Tag className="!m-0 !rounded !border-0 !bg-[var(--color-fill-2)] !px-1.5 !text-xs font-mono !text-[var(--color-text-2)] uppercase">
              {proto || 'tcp'}
            </Tag>
          ),
        },
      ]}
    >
      {(targetFields) => (
        <>
          <Form.Item
            label={t('OidLibrary.port')}
            name="port"
            rules={[
              { required: true, message: t('OidLibrary.portPlaceholder') },
              {
                validator: async (_, value) => {
                  if (value === undefined || value === null || value === '') return;
                  const num = Number(value);
                  if (!Number.isInteger(num) || num < 1 || num > 65535) {
                    throw new Error(t('OidLibrary.portPlaceholder'));
                  }
                },
              },
            ]}
          >
            <InputNumber
              min={1}
              max={65535}
              precision={0}
              placeholder="1-65535"
              className="w-full font-mono"
            />
          </Form.Item>

          {targetFields}

          <Form.Item label={t('OidLibrary.protocol')} name="protocol" initialValue="tcp">
            <Input disabled value="TCP" className="uppercase font-mono" />
          </Form.Item>
        </>
      )}
    </FingerprintPage>
  );
}
