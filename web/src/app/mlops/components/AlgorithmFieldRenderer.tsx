import React from 'react';
import { Form, Input, InputNumber, Select, Switch, Divider } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { AlgorithmConfig, FieldConfig, GroupConfig } from '@/app/mlops/types/task';
import { required } from '@/utils/formRules';
import { get } from 'lodash';

interface AlgorithmFieldRendererProps {
  config: AlgorithmConfig;
  // 用于判断依赖字段的值（用于控制显示/隐藏）
  formValues: unknown;
}

export const AlgorithmFieldRenderer: React.FC<AlgorithmFieldRendererProps> = ({
  config,
  formValues,
}) => {
  const { t } = useTranslation();

  return <>{renderAlgorithmGroups(config.groups, t, { preview: false, formValues })}</>;
};

type RenderMode = { preview: true } | { preview: false; formValues: unknown };

function renderControl(field: FieldConfig) {
  const { placeholder, options } = field;
  switch (field.type) {
    case 'inputNumber':
      return (
        <InputNumber
          style={{ width: '100%' }}
          min={field.min}
          max={field.max}
          step={field.step}
          placeholder={placeholder}
        />
      );
    case 'select':
      return <Select placeholder={placeholder} options={options} />;
    case 'multiSelect':
      return <Select mode="multiple" placeholder={placeholder} maxTagCount={3} options={options} />;
    case 'switch':
      return <Switch size="small" />;
    default:
      return <Input placeholder={placeholder} />;
  }
}

export function renderAlgorithmGroups(
  groups: AlgorithmConfig['groups'],
  t: (key: string) => string,
  mode: RenderMode,
) {
  const renderField = (field: FieldConfig, index: number) => {
    const key = mode.preview
      ? `${Array.isArray(field.name) ? field.name.join('.') : field.name}-${index}`
      : JSON.stringify(field.name);

    return (
      <Form.Item
        key={key}
        name={field.name}
        label={field.label}
        rules={field.required ? required(`${t('algorithmConfig.pleaseInput')}${field.label}`) : undefined}
        tooltip={field.tooltip}
        initialValue={field.defaultValue}
        {...(mode.preview ? {} : { layout: field.layout === 'horizontal' ? field.layout : undefined })}
        {...(field.type === 'switch' ? { valuePropName: 'checked' } : {})}
      >
        {renderControl(field)}
      </Form.Item>
    );
  };

  const renderGroup = (group: GroupConfig, groupIndex: number) => {
    // 预览展示所有配置。训练表单保留隐藏字段的位置，避免改变同组控件的状态。
    if (mode.preview && !group.fields?.length) return null;
    const fields = group.fields.map((field, index) => {
      if (mode.preview === false && field.dependencies?.length &&
          !field.dependencies.every(path => get(mode.formValues, path))) {
        return null;
      }
      return renderField(field, index);
    });
    if (!fields.some(Boolean)) return null;

    return (
      <React.Fragment key={`${group.title || 'group'}-${groupIndex}`}>
        {/* 组标题 */}
        {group.title && (
          <Divider orientation={mode.preview ? 'left' : 'start'} orientationMargin="0" plain style={{ borderColor: '#d1d5db' }}>
            {group.title}
          </Divider>
        )}

        {/* 子标题 */}
        {group.subtitle && (
          <div style={{ marginTop: group.title ? 0 : 20, marginBottom: 12, color: '#666', fontSize: 13, fontWeight: 500 }}>
            {group.subtitle}
          </div>
        )}

        {/* 字段渲染 */}
        {fields}
      </React.Fragment>
    );
  };

  return [
    groups.hyperparams?.map(renderGroup),
    groups.preprocessing?.map(renderGroup),
    groups.feature_engineering?.map(renderGroup),
  ];
}
