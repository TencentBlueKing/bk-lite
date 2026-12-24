'use client';

import React from 'react';
import { Button } from 'antd';
import EffectiveTime, {
  defaultEffectiveTime,
  EffectiveTimeValue,
} from '@/app/alarm/(pages)/settings/components/effectiveTime';
import { useTranslation } from '@/utils/i18n';
import {
  MAX_SHIELD_WINDOWS,
  persistSuppressionWindows,
  SuppressionTimeConfig,
  SuppressionTimeValue,
  suppressionWindows,
} from '@/app/alarm/utils/shieldDisplay';

interface ShieldEffectiveTimesProps {
  open: boolean;
  value?: SuppressionTimeConfig;
  onChange?: (value: SuppressionTimeConfig) => void;
}

function asControlValue(value: SuppressionTimeValue | undefined): EffectiveTimeValue {
  return {
    type: (value?.type as EffectiveTimeValue['type']) || defaultEffectiveTime.type,
    week_month: Array.isArray(value?.week_month)
      ? value.week_month.map((day) => Number(day)).filter((day) => Number.isFinite(day))
      : [],
    start_time: value?.start_time || defaultEffectiveTime.start_time,
    end_time: value?.end_time || defaultEffectiveTime.end_time,
  };
}

const ShieldEffectiveTimes: React.FC<ShieldEffectiveTimesProps> = ({
  open,
  value,
  onChange,
}) => {
  const { t } = useTranslation();
  const stored = suppressionWindows(value);
  const rows = stored.length ? stored : [defaultEffectiveTime];

  const emit = (next: SuppressionTimeValue[]) => {
    onChange?.(persistSuppressionWindows(next));
  };

  return (
    <div className="flex flex-col gap-2">
      {rows.map((window, index) => (
        <div key={index} className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <EffectiveTime
              open={open}
              controlId={`effective-time-${index}`}
              value={asControlValue(window)}
              onChange={(next) => {
                const updated = rows.map((item, itemIndex) => (itemIndex === index ? next : item));
                emit(updated);
              }}
            />
          </div>
          {rows.length > 1 ? (
            <Button
              type="link"
              danger
              onClick={() => emit(rows.filter((_, itemIndex) => itemIndex !== index))}
            >
              {t('settings.shieldStrategyForm.removeEffectiveTime', '删除')}
            </Button>
          ) : null}
        </div>
      ))}
      {rows.length < MAX_SHIELD_WINDOWS ? (
        <Button
          type="dashed"
          onClick={() => emit([...rows, { ...defaultEffectiveTime }])}
        >
          {t('settings.shieldStrategyForm.addEffectiveTime', '添加生效时间')}
        </Button>
      ) : null}
    </div>
  );
};

export default ShieldEffectiveTimes;
