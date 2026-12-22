import React from 'react';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { Form, InputNumber, Radio, Switch, Tooltip } from 'antd';
import {
  ScalarCompareMode,
  ScalarDataFields,
  ScalarNumberSettings,
  type ScalarSettingsProps,
} from '../../scalarSettingsFields';
import { ConfigSectionTitle } from '../configTitles';

interface GaugeSettingsSectionProps extends ScalarSettingsProps {
  compareAvailable?: boolean;
}

export function GaugeSettingsSection(props: GaugeSettingsSectionProps) {
  const { t, compareAvailable = false } = props;
  return (
    <div className="space-y-4">
      <ScalarDataFields {...props} kind="gauge" />
      <ConfigSectionTitle>{t('dashboard.gaugeSettings')}</ConfigSectionTitle>

      <div className="grid grid-cols-2 gap-x-4 gap-y-4 [&_.ant-form-item]:!mb-0">
        <Form.Item
          className="min-w-0"
          label={t('dashboard.gaugeShape')}
          name="gaugeShape"
          initialValue="semicircle"
        >
          <Radio.Group>
            <Radio.Button value="semicircle">
              {t('dashboard.gaugeShapeSemicircle')}
            </Radio.Button>
            <Radio.Button value="circle">
              {t('dashboard.gaugeShapeCircle')}
            </Radio.Button>
          </Radio.Group>
        </Form.Item>
        <div aria-hidden className="col-span-1" />

        <Form.Item
          className="min-w-0"
          label={
            <span>
              {t('dashboard.compareLabel')}
              <Tooltip title={t('dashboard.comparePreviousPeriodTip')}>
                <QuestionCircleOutlined className="ml-1 cursor-help text-(--color-text-3)" />
              </Tooltip>
            </span>
          }
          name="compare"
          valuePropName="checked"
        >
          <Switch disabled={!compareAvailable} />
        </Form.Item>
        <ScalarCompareMode t={t} />

        <Form.Item
          className="min-w-0"
          label={t('dashboard.gaugeMin')}
          name="gaugeMin"
          rules={[
            {
              required: true,
              message: t('common.inputMsg'),
            },
          ]}
          initialValue={0}
        >
          <InputNumber className="w-full" />
        </Form.Item>

        <Form.Item
          className="min-w-0"
          label={t('dashboard.gaugeMax')}
          name="gaugeMax"
          rules={[
            {
              required: true,
              message: t('common.inputMsg'),
            },
            ({ getFieldValue }) => ({
              validator(_, value) {
                const min = Number(getFieldValue('gaugeMin'));
                const max = Number(value);
                if (
                  !Number.isFinite(min) ||
                  !Number.isFinite(max) ||
                  max <= min
                ) {
                  return Promise.reject(
                    new Error(t('dashboard.gaugeMaxMustGreaterMin')),
                  );
                }
                return Promise.resolve();
              },
            }),
          ]}
          initialValue={100}
        >
          <InputNumber className="w-full" />
        </Form.Item>
      </div>
      <ScalarNumberSettings {...props} />
    </div>
  );
}
