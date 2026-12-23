'use client';

import { DatePicker } from 'antd';
import enUS from 'antd/es/date-picker/locale/en_US';
import zhCN from 'antd/es/date-picker/locale/zh_CN';
import { useTranslation } from '@/utils/i18n';
import dayjs from 'dayjs';
import { FieldRow } from '../../components/field-row';
import { WorkScheduleBoard } from '../../components/work-schedule-board';

interface ChangeWindow {
  id: number;
  name: string;
  start_at: string | null;
  end_at: string | null;
}

function localTime(value: string | null | undefined, format: string) {
  return value && dayjs(value).isValid() ? dayjs(value).format(format) : '';
}

const timestamp = (value: string | null) => localTime(value, 'YYYY-MM-DD HH:mm:ss') || '—';

export default function Page() {
  const { t, locale } = useTranslation();
  const antdLocale = locale.toLowerCase().startsWith('zh') ? zhCN : enUS;
  return <WorkScheduleBoard kind="changes" title={t('itsm.workSchedule.changeWindows')} columns={[
    { title: t('itsm.changeWindows.startTime'), dataIndex: 'start_at', key: 'start_at', render: timestamp },
    { title: t('itsm.changeWindows.endTime'), dataIndex: 'end_at', key: 'end_at', render: timestamp },
  ]}
    toDraft={(row?: ChangeWindow) => ({
      name: row?.name ?? '', startAt: localTime(row?.start_at, 'YYYY-MM-DDTHH:mm:ss'), endAt: localTime(row?.end_at, 'YYYY-MM-DDTHH:mm:ss'),
    })}
    validateFields={draft => {
      const start = dayjs(draft.startAt);
      const end = dayjs(draft.endAt);
      return {
        ...(start.isValid() ? {} : { startAt: t('itsm.changeWindows.startRequired') }),
        ...(end.isValid() ? {} : { endAt: t('itsm.changeWindows.endRequired') }),
        ...(start.isValid() && end.isValid() && !end.isAfter(start) ? { endAt: t('itsm.changeWindows.endAfterStart') } : {}),
      };
    }}
    toPayload={draft => ({
      name: draft.name, start_at: dayjs(draft.startAt).toISOString(), end_at: dayjs(draft.endAt).toISOString(),
    })}
    searchValues={row => [timestamp(row.start_at), timestamp(row.end_at)]}
    renderFields={(draft, setDraft, errors) => <>
      <FieldRow label={t('itsm.changeWindows.startTime')} required error={errors.startAt}><DatePicker locale={antdLocale} showTime aria-label={t('itsm.changeWindows.startTime')} status={errors.startAt ? 'error' : undefined} className="w-full"
        value={draft.startAt ? dayjs(draft.startAt) : null} styles={{ popup: { root: { zIndex: 1350 } } }}
        onChange={value => setDraft({ ...draft, startAt: value ? value.format('YYYY-MM-DDTHH:mm:ss') : '' })} /></FieldRow>
      <FieldRow label={t('itsm.changeWindows.endTime')} required error={errors.endAt}><DatePicker locale={antdLocale} showTime aria-label={t('itsm.changeWindows.endTime')} status={errors.endAt ? 'error' : undefined} className="w-full"
        value={draft.endAt ? dayjs(draft.endAt) : null} styles={{ popup: { root: { zIndex: 1350 } } }}
        onChange={value => setDraft({ ...draft, endAt: value ? value.format('YYYY-MM-DDTHH:mm:ss') : '' })} /></FieldRow>
    </>} />;
}
