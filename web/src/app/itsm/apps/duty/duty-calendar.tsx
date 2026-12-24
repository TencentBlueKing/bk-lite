'use client';

import { LeftOutlined, PlusOutlined, RightOutlined } from '@ant-design/icons';
import { Button, Calendar, DatePicker } from 'antd';
import { useTranslation } from '@/utils/i18n';
import dayjs, { type Dayjs } from 'dayjs';
import enUS from 'antd/es/date-picker/locale/en_US';
import zhCN from 'antd/es/date-picker/locale/zh_CN';

export interface DutyShift {
  id: number;
  name: string;
  day: string | null;
  members: string[];
}

export function memberNames(members: unknown): string[] {
  return Array.isArray(members) ? members.filter(member => typeof member === 'string') : [];
}

interface DutyCalendarProps {
  date: Dayjs;
  onChange: (date: Dayjs) => void;
  rows: DutyShift[];
  loading: boolean;
  create?: () => void;
  edit?: (row: DutyShift) => void;
}

export function DutyCalendar({ date, onChange, rows, loading, create, edit }: DutyCalendarProps) {
  const { t, locale } = useTranslation();
  const antdLocale = locale.toLowerCase().startsWith('zh') ? zhCN : enUS;
  const byDate = new Map<string, DutyShift[]>();
  for (const shift of rows) {
    if (!shift.day) continue;
    const shifts = byDate.get(shift.day) ?? [];
    shifts.push(shift);
    byDate.set(shift.day, shifts);
  }

  const selectedDate = date.format('YYYY-MM-DD');
  const selectedShifts = byDate.get(selectedDate) ?? [];
  const detailTitle = t('itsm.dutyCalendar.scheduleOnDate', undefined, { date: selectedDate });

  return <div aria-busy={loading} className="min-w-0">
    <div className="mb-4 flex flex-wrap items-center gap-1">
      <Button aria-label={t('itsm.dutyCalendar.previousMonth')} icon={<LeftOutlined />} onClick={() => onChange(date.subtract(1, 'month'))} />
      <DatePicker locale={antdLocale} picker="month" aria-label={t('itsm.dutyCalendar.chooseMonth')} className="[&_input]:cursor-pointer" value={date} allowClear={false}
        format={locale.toLowerCase().startsWith('zh') ? 'YYYY年M月' : 'MMM YYYY'} onChange={value => value && onChange(value)} />
      <Button aria-label={t('itsm.dutyCalendar.nextMonth')} icon={<RightOutlined />} onClick={() => onChange(date.add(1, 'month'))} />
      <Button onClick={() => onChange(dayjs())}>{t('itsm.dutyCalendar.today')}</Button>
    </div>
    <div className="grid min-w-0 grid-cols-1 items-stretch gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <Calendar locale={antdLocale} className="[&_.ant-picker-panel]:overflow-hidden [&_.ant-picker-panel]:rounded-md [&_.ant-picker-panel]:!border-0 [&_.ant-picker-body]:!p-0 [&_.ant-picker-content]:border-collapse [&_.ant-picker-cell]:!p-0 [&_.ant-picker-cell]:cursor-pointer [&_th]:border [&_th]:border-solid [&_th]:border-[var(--color-border)] [&_th]:bg-[color-mix(in_srgb,var(--color-fill-1)_40%,var(--color-bg))] [&_th]:!px-2 [&_th]:!py-1.5 [&_th]:!text-left [&_th]:text-xs [&_th]:font-normal [&_th]:text-[var(--color-text-3)] [&_td]:border [&_td]:border-solid [&_td]:border-[var(--color-border)]" value={date} mode="month" onChange={onChange}
        headerRender={() => null}
        fullCellRender={day => {
          const key = day.format('YYYY-MM-DD');
          const shifts = byDate.get(key) ?? [];
          const selected = key === selectedDate;
          const isInMonth = day.isSame(date, 'month');
          const isToday = day.isSame(dayjs(), 'day');
          const tone = selected ? 'bg-[var(--color-primary-bg-active)]' : isInMonth ? 'hover:bg-[var(--color-fill-1)]' : 'bg-[color-mix(in_srgb,var(--color-fill-1)_40%,var(--color-bg))] text-[var(--color-text-3)] hover:bg-[var(--color-fill-1)]';
          const scheduleLabel = shifts.length === 1
            ? t('itsm.dutyCalendar.oneShiftOnDate', undefined, { date: key })
            : t('itsm.dutyCalendar.shiftsOnDate', undefined, { date: key, count: shifts.length });
          return <button type="button" aria-label={loading ? t('itsm.dutyCalendar.loadingDate', undefined, { date: key }) : scheduleLabel} aria-pressed={selected}
            className={`flex h-20 w-full min-w-0 cursor-pointer flex-col overflow-hidden px-2 py-1.5 text-left focus-visible:outline focus-visible:outline-[var(--color-primary)] ${tone}`}
            onClick={event => {
              event.stopPropagation();
              onChange(day);
            }}>
            <span className={`inline-flex h-6 min-w-6 items-center justify-center self-start rounded-full px-1 text-sm tabular-nums ${isToday ? 'bg-[var(--color-primary)] font-medium text-white' : ''}`}>{day.date()}</span>
            {loading && <span aria-hidden="true" className="mt-1 h-3 w-2/3 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />}
            {shifts.slice(0, shifts.length > 2 ? 1 : 2).map(shift => <span key={shift.id} title={shift.name}
              className="mt-1.5 block w-full min-w-0 truncate text-xs leading-4 text-[var(--color-text-1)]">{shift.name}</span>)}
            {shifts.length > 2 && <span className="mt-1 block text-xs font-semibold leading-4 tabular-nums text-[var(--color-text-3)]">+{shifts.length - 1}</span>}
          </button>;
        }} />
      <section aria-label={detailTitle} className="flex min-h-0 min-w-0 flex-col self-stretch overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)]">
        <div className="flex items-center justify-between gap-2 border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35 px-3 py-2">
          <h3 className="m-0 min-w-0 truncate text-[13px] font-semibold text-[var(--color-text-1)]">{detailTitle}</h3>
          {create && <Button size="small" className="shrink-0" icon={<PlusOutlined aria-hidden />} onClick={create}>{t('itsm.dutyCalendar.createShift')}</Button>}
        </div>
        <div className="min-h-0 flex-1">
          {loading ? <div role="status" aria-label={t('itsm.common.dutyLoading')} className="space-y-2 p-3">
            <div aria-hidden="true" className="h-4 w-2/3 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
            <div aria-hidden="true" className="h-4 w-1/3 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
          </div> : selectedShifts.length === 0 ? <p className="m-0 p-3 text-center text-xs text-[var(--color-text-3)]">{t('itsm.dutyCalendar.emptyDay')}</p>
          : <ul className="mb-0 list-none space-y-2 px-3 py-2">
            {selectedShifts.map(shift => {
              const members = memberNames(shift.members);
              const body = <>
                <div className="truncate text-sm text-[var(--color-text-1)]">{shift.name}</div>
                {members.length > 0 && <p className="m-0 mt-0.5 text-xs leading-5 text-[var(--color-text-3)]">{members.join(locale.toLowerCase().startsWith('zh') ? '、' : ', ')}</p>}
              </>;
              const rowClass = 'w-full rounded-md bg-[var(--color-fill-1)] px-2 py-2 text-left';
              return <li key={shift.id}>
                {edit ? <button type="button" className={`${rowClass} cursor-pointer hover:bg-[var(--color-fill-2)] focus-visible:outline focus-visible:outline-[var(--color-primary)]`} onClick={() => edit(shift)}>{body}</button>
                : <div className={rowClass}>{body}</div>}
              </li>;
            })}
          </ul>}
        </div>
      </section>
    </div>
  </div>;
}
