import React from 'react';
import { Form, Tooltip } from 'antd';
import type { FormItemProps } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';

interface CollectorFieldProps extends Pick<FormItemProps, 'name' | 'rules'> {
  label: string;
  hint?: React.ReactNode;
  children: React.ReactElement;
  wide?: boolean;
  last?: boolean;
  valuePropName?: 'checked';
  requiredMark?: 'beforeHint' | 'afterHint';
}

export function multilineHint(text: string) {
  return <div style={{ whiteSpace: 'pre-line' }}>{text}</div>;
}

export function CollectorField({
  name, label, hint, children, wide, last, valuePropName, rules, requiredMark
}: CollectorFieldProps) {
  const mark = <span className="text-red-500 ml-[2px]">*</span>;
  return (
    <Form.Item className={last ? 'mb-0' : 'mb-[10px]'}>
      <div className="flex items-center">
        <div className={wide
          ? 'flex items-center w-[120px] shrink-0 mr-[10px]'
          : 'flex items-center w-[100px] shrink-0 mr-[10px]'}>
          <span className="whitespace-nowrap">{label}</span>
          {requiredMark === 'beforeHint' && mark}
          {hint !== undefined && (
            <Tooltip title={hint}>
              <QuestionCircleOutlined className="text-[var(--ant-color-text-description)] ml-[4px]" />
            </Tooltip>
          )}
          {requiredMark === 'afterHint' && mark}
        </div>
        <Form.Item
          className={valuePropName === 'checked' ? 'mb-0' : 'mb-0 flex-1'}
          name={name}
          {...(valuePropName && { valuePropName })}
          {...(rules && { rules })}
        >
          {children}
        </Form.Item>
      </div>
    </Form.Item>
  );
}
