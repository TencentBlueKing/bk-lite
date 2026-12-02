'use client';

import { DatePicker } from 'antd';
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
  return <WorkScheduleBoard kind="changes" title="变更窗口" columns={[
    { title: '开始时间', dataIndex: 'start_at', key: 'start_at', render: timestamp },
    { title: '结束时间', dataIndex: 'end_at', key: 'end_at', render: timestamp },
  ]}
    toDraft={(row?: ChangeWindow) => ({
      name: row?.name ?? '', startAt: localTime(row?.start_at, 'YYYY-MM-DDTHH:mm:ss'), endAt: localTime(row?.end_at, 'YYYY-MM-DDTHH:mm:ss'),
    })}
    validateFields={draft => {
      const start = dayjs(draft.startAt);
      const end = dayjs(draft.endAt);
      return {
        ...(start.isValid() ? {} : { startAt: '请选择开始时间' }),
        ...(end.isValid() ? {} : { endAt: '请选择结束时间' }),
        ...(start.isValid() && end.isValid() && !end.isAfter(start) ? { endAt: '结束时间须晚于开始时间' } : {}),
      };
    }}
    toPayload={draft => ({
      name: draft.name, start_at: dayjs(draft.startAt).toISOString(), end_at: dayjs(draft.endAt).toISOString(),
    })}
    searchValues={row => [timestamp(row.start_at), timestamp(row.end_at)]}
    renderFields={(draft, setDraft, errors) => <>
      <FieldRow label="开始时间" required error={errors.startAt}><DatePicker showTime aria-label="开始时间" status={errors.startAt ? 'error' : undefined} className="w-full"
        value={draft.startAt ? dayjs(draft.startAt) : null} styles={{ popup: { root: { zIndex: 1350 } } }}
        onChange={value => setDraft({ ...draft, startAt: value ? value.format('YYYY-MM-DDTHH:mm:ss') : '' })} /></FieldRow>
      <FieldRow label="结束时间" required error={errors.endAt}><DatePicker showTime aria-label="结束时间" status={errors.endAt ? 'error' : undefined} className="w-full"
        value={draft.endAt ? dayjs(draft.endAt) : null} styles={{ popup: { root: { zIndex: 1350 } } }}
        onChange={value => setDraft({ ...draft, endAt: value ? value.format('YYYY-MM-DDTHH:mm:ss') : '' })} /></FieldRow>
    </>} />;
}
