import { runWithLoading } from '@/utils/runWithLoading';
import { useEffect, useRef, useState } from 'react';
import { DatePicker, Form, Input, InputNumber, Radio, Segmented, Select, Spin, TimePicker } from 'antd';
import type useJobApi from '@/app/job/api';
import { describeCron } from '@/app/job/utils/scheduleDescription';
import { useTranslation } from '@/utils/i18n';
import type { Schedule } from './schedule';

interface Props {
  schedule: Schedule;
  onChange: (value: Schedule) => void;
  getCrontabPreview: ReturnType<typeof useJobApi>['getCrontabPreview'];
}

export default function ScheduleFields({ schedule, onChange, getCrontabPreview }: Props) {
  const { t } = useTranslation();
  const { strategy: scheduleStrategy, simpleType: simpleScheduleType, parts } = schedule;
  const expression = parts.join(' ');
  const [nextRuns, setNextRuns] = useState<string[]>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const preview = useRef(getCrontabPreview);
  preview.current = getCrontabPreview;

  useEffect(() => {
    if (scheduleStrategy !== 'advanced' || expression.split(' ').length !== 5) return;
    const timer = setTimeout(() =>
      runWithLoading(
        setPreviewLoading,
        () => preview.current(expression),
        (res) => {
          if (res.result && res.data?.next_runs) setNextRuns(res.data.next_runs);
        },
        () => setNextRuns([]),
      ), 500);
    return () => clearTimeout(timer);
  }, [expression, scheduleStrategy]);

  const updatePart = (index: number, value: string) => {
    onChange({ ...schedule, parts: parts.map((part, i) => i === index ? value : part) });
  };

  return (
    <Form.Item label={t('job.scheduleStrategy')} required>
      <Segmented
        className="w-fit mb-4"
        options={[
          { label: t('job.simpleStrategy'), value: 'simple' },
          { label: t('job.advancedStrategy'), value: 'advanced' },
        ]}
        value={scheduleStrategy}
        onChange={(value) => onChange({ ...schedule, strategy: value as Schedule['strategy'] })}
      />

      {scheduleStrategy === 'simple' ? (
        <div className="space-y-3">
          <Radio.Group
            value={simpleScheduleType}
            onChange={(e) => onChange({ ...schedule, simpleType: e.target.value })}
            className="flex flex-col gap-3"
          >
            <Radio value="daily" className="flex items-center">
              <span className="mr-2">{t('job.dailyOnce')}</span>
              <Form.Item name="dailyTime" noStyle>
                <TimePicker
                  format="HH:mm"
                  disabled={simpleScheduleType !== 'daily'}
                  className="w-24"
                />
              </Form.Item>
            </Radio>
            <Radio value="hourly">
              <span className="inline-flex items-center flex-nowrap whitespace-nowrap">
                <span className="mr-2">{t('job.every')}</span>
                <Form.Item name="hourlyInterval" noStyle>
                  <Select disabled={simpleScheduleType !== 'hourly'} className="w-20">
                    {[1, 2, 3, 4, 6, 8, 12].map((n) => (
                      <Select.Option key={n} value={n}>{n}</Select.Option>
                    ))}
                  </Select>
                </Form.Item>
                <span className="mx-2 whitespace-nowrap">{t('job.hoursAt')}</span>
                <Form.Item name="hourlyMinute" noStyle>
                  <InputNumber min={0} max={59} disabled={simpleScheduleType !== 'hourly'} className="w-28" />
                </Form.Item>
                <span className="ml-2">{t('job.minute')}</span>
              </span>
            </Radio>
            <Radio value="once" className="flex items-center">
              <span className="mr-2">{t('job.executeOnceAt')}</span>
              <Form.Item name="onceDateTime" noStyle>
                <DatePicker
                  showTime
                  disabled={simpleScheduleType !== 'once'}
                  format="YYYY-MM-DD HH:mm"
                />
              </Form.Item>
            </Radio>
          </Radio.Group>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="text-(--color-text-3) flex gap-2 pl-1 text-xs">
            <span className="w-20 text-center">{t('job.cronMinute')}</span>
            <span className="w-20 text-center">{t('job.cronHour')}</span>
            <span className="w-20 text-center">{t('job.cronDay')}</span>
            <span className="w-20 text-center">{t('job.cronMonth')}</span>
            <span className="w-20 text-center">{t('job.cronWeek')}</span>
          </div>
          <div className="flex gap-2">
            {parts.map((value, index) => (
              <Input
                key={index}
                value={value}
                onChange={(e) => updatePart(index, e.target.value)}
                onBlur={(e) => { if (!e.target.value.trim()) updatePart(index, '*'); }}
                className="w-20 border-[var(--color-primary)] text-center font-mono"
              />
            ))}
          </div>
          <div className="w-[27rem] text-center text-sm text-(--color-text-2)">
            {describeCron(expression, t)}
          </div>
          <div className="w-[27rem] text-center text-sm">
            {previewLoading ? (
              <>
                <span className="text-(--color-text-3) text-xs">{t('job.cronNextRun')}</span>
                <Spin size="small" className="ml-2" />
              </>
            ) : nextRuns.length > 0 ? (
              <>
                <span className="text-(--color-text-3) text-xs">{t('job.cronNextRun')}</span>
                <div className="mt-1 max-h-13.5 overflow-y-auto space-y-0.5">
                  {nextRuns.map((time, idx) => (
                    <div key={idx} className="text-(--color-text-3) font-mono text-xs">
                      {time}
                    </div>
                  ))}
                </div>
                {nextRuns.length > 3 && (
                  <div className="text-(--color-text-4) mt-0.5 text-xs">···</div>
                )}
              </>
            ) : null}
          </div>
        </div>
      )}
    </Form.Item>
  );
}
