import React from 'react';
import { Form, Select, Switch, Tooltip } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';
import Password from '@/components/password';

export type FieldName = 'paths' | 'hosts' | 'password';

export interface FilebeatField {
  name: FieldName;
  initial: string[] | string;
  hint: string;
  placeholder: string;
  label?: string;
  labelClass?: string;
  required?: boolean;
  outerClass?: string;
}

export interface FilebeatSection {
  form: string;
  module?: string;
  flat?: string;
  fixed?: boolean;
  hideable?: boolean;
  initialEnabled: boolean;
  title: string;
  description: string;
  fields: readonly FilebeatField[];
}

export interface FormOptions {
  disabledFormItems?: Record<string, boolean>;
  hiddenFormItems?: Record<string, boolean>;
  isEdit?: boolean;
}

const fieldClass = 'flex items-center w-[100px] mr-[10px]';
const panelClass = 'bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]';

export function filebeatFormSections(
  sections: readonly FilebeatSection[],
  options: FormOptions,
  t: (key: string) => string
) {
  const { disabledFormItems = {}, hiddenFormItems = {}, isEdit = false } = options;

  const renderField = (section: FilebeatSection, field: FilebeatField) => (
    <Form.Item key={field.name} className={field.outerClass || 'mb-0'}>
      <div className="flex items-center">
        <div className={field.labelClass || fieldClass}>
          <span>{t(field.label || 'log.integration.logPath')}</span>
          {field.required !== false && <span className="text-red-500 ml-[2px]">*</span>}
          <Tooltip title={t(field.hint)}>
            <QuestionCircleOutlined className="text-[var(--ant-color-text-description)] ml-[4px]" />
          </Tooltip>
        </div>
        <Form.Item
          className="mb-0 flex-1"
          name={[section.form, field.name]}
          {...(field.required !== false && { rules: [{ required: true, message: t('common.required') }] })}
        >
          {field.name === 'password' ? (
            <Password
              trimOuterWhitespace
              placeholder={t(field.placeholder)}
              disabled={disabledFormItems[`${section.form}_${field.name}`]}
              clickToEdit={isEdit}
            />
          ) : (
            <Select
              mode="tags"
              placeholder={field.placeholder}
              disabled={disabledFormItems[`${section.form}_${field.name}`]}
              suffixIcon={null}
              open={false}
            />
          )}
        </Form.Item>
      </div>
    </Form.Item>
  );

  return (
    <>
      {sections.map((section) => {
        if (section.hideable && hiddenFormItems[section.form]) return null;
        if (section.fixed) {
          return (
            <React.Fragment key={section.form}>
              <Form.Item noStyle name={[section.form, 'enabled']} initialValue={true}>
                <input type="hidden" />
              </Form.Item>
              <div className="font-semibold mb-[8px]">{t(section.title)}</div>
              <div className="text-[var(--color-text-3)] mb-[12px]">{t(section.description)}</div>
              <div className={panelClass}>{section.fields.map((field) => renderField(section, field))}</div>
            </React.Fragment>
          );
        }
        return (
          <React.Fragment key={section.form}>
            <Form.Item layout="vertical" className="mb-[8px]">
              <div className="flex items-center">
                <span className="mr-[10px] font-semibold">{t(section.title)}</span>
                <Form.Item noStyle name={[section.form, 'enabled']}>
                  <Switch disabled={disabledFormItems[`${section.form}_enabled`]} />
                </Form.Item>
              </div>
            </Form.Item>
            <div className="text-[var(--color-text-3)] mb-[12px]">{t(section.description)}</div>
            <Form.Item
              className="mb-[0]"
              shouldUpdate={(prevValues, curValues) =>
                prevValues?.[section.form]?.enabled !== curValues?.[section.form]?.enabled
              }
            >
              {({ getFieldValue }) => {
                const enabled = getFieldValue([section.form, 'enabled']);
                return (
                  <div className={`${panelClass} ${!enabled ? 'hidden' : ''}`}>
                    {enabled && section.fields.map((field) => renderField(section, field))}
                  </div>
                );
              }}
            </Form.Item>
          </React.Fragment>
        );
      })}
    </>
  );
}
