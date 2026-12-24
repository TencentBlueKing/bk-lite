'use client';

import { invalidMatchRules } from '@/app/alarm/utils/multivalueRules';

import React, { useEffect, useState } from 'react';
import MatchRule from '@/app/alarm/(pages)/settings/components/matchRule';
import { defaultEffectiveTime } from '@/app/alarm/(pages)/settings/components/effectiveTime';
import ShieldEffectiveTimes from './shieldEffectiveTimes';
import { useTranslation } from '@/utils/i18n';
import { useSettingApi } from '@/app/alarm/api/settings';
import { useCommon } from '@/app/alarm/context/common';
import { STATUS_TEXT } from '@/app/alarm/constants/colors';
import { shieldRuntimeColor, shieldRuntimeLabelKey } from '@/app/alarm/utils/shieldDisplay';
import { formatUserDisplayName, UserDisplayItem } from '@/utils/userDisplay';
import { Form, Input, Radio, Button, Drawer, message } from 'antd';

interface OperateModalProps {
  open: boolean;
  currentRow?: any;
  onClose: () => void;
  onSuccess?: () => void;
}

const OperateModalPage: React.FC<OperateModalProps> = ({
  open,
  currentRow,
  onClose,
  onSuccess,
}) => {
  const { t } = useTranslation();
  const { userList } = useCommon();
  const { createShield, updateShield } = useSettingApi();
  const [form] = Form.useForm();
  const [submitLoading, setSubmitLoading] = useState(false);

  const handleClose = () => {
    form.resetFields();
    onClose();
  };

  useEffect(() => {
    if (open) {
      if (currentRow) {
        form.setFieldsValue({
          name: currentRow.name,
          match_type: currentRow.match_type,
          match_rules: currentRow.match_rules,
          suppression_time: currentRow.suppression_time,
        });
      } else {
        form.resetFields();
        form.setFieldsValue({
          match_type: 'all',
          suppression_time: defaultEffectiveTime,
        });
      }
    }
  }, [open, currentRow, form]);

  const ruleType = Form.useWatch('match_type', form);
  const runtimeLabelKey = shieldRuntimeLabelKey(currentRow?.runtime_status);

  const onFinish = async (values: any) => {
    setSubmitLoading(true);
    try {
      const params: any = {
        name: values.name,
        match_type: values.match_type,
        suppression_time: values.suppression_time,
      };
      if (values.match_type === 'filter') {
        params.match_rules = values.match_rules;
      }
      if (currentRow?.id) {
        await updateShield(currentRow.id, params);
      } else {
        await createShield(params);
      }
      message.success(
        currentRow ? t('alarmCommon.successOperate') : t('common.addSuccess')
      );
      handleClose();
      onSuccess?.();
    } catch {
      message.error(t('alarmCommon.operateFailed'));
    } finally {
      setSubmitLoading(false);
    }
  };

  return (
    <Drawer
      title={
        currentRow
          ? t('settings.shieldStrategyForm.editTitle') + ` - ${currentRow.name}`
          : t('settings.shieldStrategyForm.addTitle')
      }
      placement="right"
      width={720}
      open={open}
      onClose={handleClose}
      maskClosable={false}
      footer={
        <div style={{ textAlign: 'right' }}>
          <Button
            type="primary"
            loading={submitLoading}
            onClick={() => form.submit()}
          >
            {t('settings.assignStrategy.submit')}
          </Button>
          <Button style={{ marginLeft: 8 }} onClick={handleClose}>
            {t('common.cancel')}
          </Button>
        </div>
      }
    >
      <Form
        form={form}
        layout="vertical"
        onFinish={onFinish}
      >
        {currentRow ? (
          <div className="mb-6 grid grid-cols-2 gap-4">
            <div>
              <div className="mb-1 text-[var(--color-text-3)]">{t('settings.shieldDisplay.creator')}</div>
              <div>{formatUserDisplayName(currentRow.created_by, userList as UserDisplayItem[])}</div>
            </div>
            <div>
              <div className="mb-1 text-[var(--color-text-3)]">{t('settings.shieldDisplay.enableStatus')}</div>
              <div style={{ color: currentRow.is_active ? STATUS_TEXT.ACTIVE_GREEN : STATUS_TEXT.INACTIVE_RED }}>
                {currentRow.is_active ? t('settings.shieldDisplay.enabled') : t('settings.shieldDisplay.disabled')}
              </div>
            </div>
            <div>
              <div className="mb-1 text-[var(--color-text-3)]">{t('settings.shieldDisplay.runtimeStatus')}</div>
              <div style={{ color: shieldRuntimeColor(currentRow.runtime_status) }}>
                {runtimeLabelKey ? t(runtimeLabelKey) : '--'}
              </div>
            </div>
          </div>
        ) : null}
        <Form.Item
          name="name"
          label={t('settings.assignName')}
          rules={[
            {
              required: true,
              message: t('common.inputTip'),
            },
          ]}
        >
          <Input placeholder={t('common.inputTip')} />
        </Form.Item>
        <Form.Item
          initialValue="all"
          name="match_type"
          label={t('settings.assignStrategy.formMatchingRules')}
          rules={[{ required: true, message: t('common.inputTip') }]}
        >
          <Radio.Group className="mt-1">
            <Radio value="all">{t('settings.assignStrategy.ruleAll')}</Radio>
            <Radio value="filter">
              {t('settings.assignStrategy.ruleFilter')}
            </Radio>
          </Radio.Group>
        </Form.Item>

        {ruleType === 'filter' && (
          <Form.Item
            name="match_rules"
            validateTrigger={[]}
            className="mb-6"
            rules={[
              {
                validator: (_, value: any[][]) => {
                  if (invalidMatchRules(value, false, "shield")) {
                    return Promise.reject(new Error(t('common.inputTip')));
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            <MatchRule scope="shield" levelType="event" monitorSourceField="push_source_id" />
          </Form.Item>
        )}

        <Form.Item
          name="suppression_time"
          label={t('settings.assignStrategy.effectiveTime')}
          initialValue={defaultEffectiveTime}
          rules={[{ required: true, message: t('common.selectTip') }]}
        >
          <ShieldEffectiveTimes open={open} />
        </Form.Item>
      </Form>
    </Drawer>
  );
};

export default OperateModalPage;
