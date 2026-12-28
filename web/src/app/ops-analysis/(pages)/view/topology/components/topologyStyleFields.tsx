import React from 'react';
import { ColorPicker, Form, InputNumber } from 'antd';
import { useTranslation } from '@/utils/i18n';

interface ColorFieldProps {
  name: 'textColor' | 'nameColor' | 'backgroundColor' | 'borderColor' | 'lineColor';
  readonly: boolean;
}

export function ColorField({ name, readonly }: ColorFieldProps) {
  const { t } = useTranslation();
  const label = name === 'lineColor' ? 'topology.edgeConfig.lineColor' : `topology.nodeConfig.${name}`;

  return (
    <Form.Item label={t(label)} name={name}>
      <ColorPicker disabled={readonly} size="small" showText allowClear format="hex" />
    </Form.Item>
  );
}

interface PixelFieldProps {
  name: 'width' | 'height' | 'fontSize' | 'nameFontSize' | 'iconPadding' | 'borderWidth' | 'lineWidth';
  min: number;
  max: number;
  readonly: boolean;
}

export function PixelField({ name, min, max, readonly }: PixelFieldProps) {
  const { t } = useTranslation();
  const edge = name === 'lineWidth';
  const label = edge ? 'topology.edgeConfig.lineWidth' : `topology.nodeConfig.${name}`;

  return (
    <Form.Item label={t(label)} name={name}>
      <InputNumber
        min={min}
        max={max}
        step={1}
        addonAfter="px"
        disabled={readonly}
        placeholder={t('common.inputMsg')}
        className={edge ? 'w-[120px]' : undefined}
        style={edge ? undefined : { width: '120px' }}
      />
    </Form.Item>
  );
}
