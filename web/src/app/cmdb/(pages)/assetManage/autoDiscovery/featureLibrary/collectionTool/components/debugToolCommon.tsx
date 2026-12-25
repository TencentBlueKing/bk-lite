'use client';

import React from 'react';
import { Form, Input, InputNumber, Select } from 'antd';
import type { FormInstance } from 'antd';
import { required } from '@/utils/formRules';
import { useTranslation } from '@/utils/i18n';

const MASKED = '••••••';
const IPV4_REG =
  /^((2[0-4]\d|25[0-5]|[01]?\d\d?)\.){3}(2[0-4]\d|25[0-5]|[01]?\d\d?)$/;

interface TargetFieldsProps {
  accessPointOptions: Array<{ value: string; label: string }>;
  portName: 'port' | 'snmp_port';
  portLabel: 'CollectTool.port' | 'CollectTool.snmpPort';
}

export function TargetFields({ accessPointOptions, portName, portLabel }: TargetFieldsProps) {
  const { t } = useTranslation();

  return (
    <>
      <Form.Item
        label={t('CollectTool.targetIp')}
        name="target"
        rules={[
          { required: true, message: t('CollectTool.required') },
          {
            validator: (_, value: string) => {
              if (!value || IPV4_REG.test(value.trim())) {
                return Promise.resolve();
              }
              return Promise.reject(new Error(t('common.inputMsg') + t('CollectTool.targetIp')));
            },
          },
        ]}
      >
        <Input placeholder="10.0.0.1" autoComplete="off-target" />
      </Form.Item>

      <Form.Item label={t(portLabel)} name={portName} rules={required(t('CollectTool.required'))}>
        <InputNumber min={1} max={65535} className="w-full" />
      </Form.Item>

      <Form.Item
        label={t('CollectTool.accessPoint')}
        name="access_point_id"
        rules={required(t('CollectTool.required'))}
      >
        <Select
          placeholder={t('CollectTool.selectAccessPoint')}
          options={accessPointOptions}
        />
      </Form.Item>
    </>
  );
}

export function maskedFieldHandlers(form: FormInstance, hasPrefill: boolean) {
  return (fieldName: string) => ({
    onFocus: (event: React.FocusEvent<HTMLInputElement>) => {
      if (event.target.value === MASKED) {
        form.setFieldValue(fieldName, '');
      }
    },
    onBlur: (event: React.FocusEvent<HTMLInputElement>) => {
      const value = event.target.value;
      if (hasPrefill && (!value || value.trim() === '')) {
        form.setFieldValue(fieldName, MASKED);
      }
    },
  });
}
