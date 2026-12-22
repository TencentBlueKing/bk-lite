'use client';

import React, { useImperativeHandle, useState } from 'react';
import { Button, Checkbox, Form, Input, InputNumber, Select, message } from 'antd';
import type { SelectProps } from 'antd';
import GroupSelect from '@/components/group-tree-select';
import { useTranslation } from '@/utils/i18n';

interface Column {
  name: string;
  label: string;
  type: string;
  enable_row_filter?: boolean;
  options?: SelectProps['options'];
  widget_props?: {
    placeholder?: string;
    min?: number;
    precision?: number;
    addonAfter?: string;
  };
}

interface Config {
  columns: Column[];
  selectedRows: unknown[];
  nodeList?: SelectProps['options'];
}

type Values = Record<string, unknown>;
export interface BatchEditRef {
  showModal: (config: Config) => void;
}

export interface BatchEditProps {
  onSuccess: (fields: Values) => void;
}

interface PasswordField {
  render: (props: { disabled: boolean; placeholder: string }) => React.ReactElement;
  normalize: (values: Values, columns: Column[]) => { values: Values; changedFields: string[] };
}

export function useCollectionBatchEdit(
  ref: React.ForwardedRef<BatchEditRef>,
  { onSuccess }: BatchEditProps,
  password?: PasswordField,
) {
  const { t } = useTranslation();
  const [form] = Form.useForm<Values>();
  const [visible, setVisible] = useState(false);
  const [{ columns, nodeList }, setConfig] = useState<Pick<Config, 'columns' | 'nodeList'>>({ columns: [] });
  const [enabled, setEnabled] = useState<Record<string, boolean>>({});

  useImperativeHandle(ref, () => ({
    showModal(config) {
      setConfig({ columns: config.columns || [], nodeList: config.nodeList || [] });
      setEnabled({});
      form.resetFields();
      setVisible(true);
    },
  }));

  const cancel = () => {
    setVisible(false);
    setEnabled({});
    form.resetFields();
  };

  const submit = () => {
    try {
      let values = form.getFieldsValue();
      if (password) {
        const normalized = password.normalize(values, columns);
        values = normalized.values;
        if (normalized.changedFields.length) {
          form.setFieldsValue(values);
          message.warning(t('common.passwordWhitespaceTrimmed'));
        }
      }
      const entries = Object.entries(values).filter(
        ([, value]) => value != null && value !== '' && !(Array.isArray(value) && value.length === 0),
      );
      if (!entries.length) {
        message.warning(t('monitor.integrations.batchEditEmptyWarning'));
        return;
      }
      onSuccess(Object.fromEntries(entries));
      setVisible(false);
    } catch (error) {
      console.error('Form validation failed:', error);
    }
  };

  const control = (column: Column, disabled: boolean) => {
    const { type, name, widget_props: widget } = column;
    const props = { disabled, placeholder: widget?.placeholder || '' };
    switch (type) {
      case 'inputNumber':
        return (
          <InputNumber
            {...props}
            className="w-full"
            min={widget?.min}
            precision={widget?.precision}
            addonAfter={widget?.addonAfter}
          />
        );
      case 'select':
        return (
          <Select
            {...props}
            showSearch
            optionFilterProp="label"
            options={name === 'node_ids' ? nodeList : column.options || []}
          />
        );
      case 'group_select':
        return <GroupSelect {...props} />;
      case 'password':
        return password?.render(props) ?? <Input {...props} />;
      default:
        return <Input {...props} />;
    }
  };

  const fields = (
    <Form form={form} layout="vertical">
      <div className="flex flex-wrap gap-4">
        {columns.map((column) => {
          const { name, label } = column;
          const locked = column.enable_row_filter === true;
          return (
            <div key={name} className="mb-4 w-[calc(50%-8px)]">
              <div className="mb-2">
                <Checkbox
                  checked={enabled[name]}
                  disabled={locked}
                  onChange={({ target }) => {
                    const checked = target.checked;
                    setEnabled((prev) => ({ ...prev, [name]: checked }));
                    if (!checked) form.setFieldValue(name, undefined);
                  }}
                >
                  {label}
                </Checkbox>
              </div>
              <Form.Item name={name} className="mb-0">
                {control(column, locked || !enabled[name])}
              </Form.Item>
            </div>
          );
        })}
      </div>
    </Form>
  );
  const footer = (
    <div>
      <Button className="mr-[10px]" type="primary" onClick={submit}>
        {t('common.confirm')}
      </Button>
      <Button onClick={cancel}>{t('common.cancel')}</Button>
    </div>
  );

  return { visible, cancel, title: t('common.batchEdit'), fields, footer };
}
