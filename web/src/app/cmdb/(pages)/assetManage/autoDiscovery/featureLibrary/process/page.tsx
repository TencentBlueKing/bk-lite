'use client';

import React from 'react';
import { Form, Input } from 'antd';
import { useProcessFingerprintApi } from '@/app/cmdb/api';
import { useTranslation } from '@/utils/i18n';
import FingerprintPage from '../FingerprintPage';

const renderPattern = (value: string) => value ? (
  <span className="font-mono text-xs text-[var(--color-text-1)]">{value}</span>
) : (
  <span className="text-[var(--color-text-3)]">-</span>
);

export default function ProcessFingerprintPage() {
  const { t } = useTranslation();
  const {
    getProcessFingerprintList,
    createProcessFingerprint,
    updateProcessFingerprint,
    deleteProcessFingerprint,
  } = useProcessFingerprintApi();

  const requirePattern = (other: 'linux_process' | 'windows_image') => (
    { getFieldValue }: { getFieldValue: (name: string) => unknown }
  ) => ({
    validator: async (_: unknown, value: unknown) => {
      if (!String(value || '').trim() && !String(getFieldValue(other) || '').trim()) {
        throw new Error(t('OidLibrary.processRuleRequired'));
      }
    },
  });

  return (
    <FingerprintPage
      kind="process"
      list={getProcessFingerprintList}
      update={updateProcessFingerprint}
      remove={deleteProcessFingerprint}
      create={(values) => createProcessFingerprint({
        target_type: values.target_type,
        linux_process: (values.linux_process || '').trim(),
        windows_image: (values.windows_image || '').trim(),
      })}
      columns={[
        {
          title: t('OidLibrary.linuxProcess'),
          dataIndex: 'linux_process',
          key: 'linux_process',
          render: renderPattern,
        },
        {
          title: t('OidLibrary.windowsImage'),
          dataIndex: 'windows_image',
          key: 'windows_image',
          width: 180,
          render: renderPattern,
        },
      ]}
    >
      {(targetFields) => (
        <>
          {targetFields}

          <Form.Item
            label={t('OidLibrary.linuxProcess')}
            name="linux_process"
            extra={t('OidLibrary.linuxProcessHint')}
            dependencies={['windows_image']}
            rules={[requirePattern('windows_image')]}
          >
            <Input className="font-mono" placeholder={t('OidLibrary.linuxProcessPlaceholder')} />
          </Form.Item>

          <Form.Item
            label={t('OidLibrary.windowsImage')}
            name="windows_image"
            extra={t('OidLibrary.windowsImageHint')}
            dependencies={['linux_process']}
            rules={[requirePattern('linux_process')]}
          >
            <Input className="font-mono" placeholder={t('OidLibrary.windowsImagePlaceholder')} />
          </Form.Item>
        </>
      )}
    </FingerprintPage>
  );
}
