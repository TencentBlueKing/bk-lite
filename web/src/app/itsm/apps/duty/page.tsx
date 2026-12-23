'use client';

import { DatePicker, Segmented } from 'antd';
import enUS from 'antd/es/date-picker/locale/en_US';
import zhCN from 'antd/es/date-picker/locale/zh_CN';
import dayjs from 'dayjs';
import { useTranslation } from '@/utils/i18n';
import { useContext, useState } from 'react';
import { UserInfoContext } from '@/context/userInfo';
import { FieldRow } from '../../components/field-row';
import { ItsmListTabs } from '../../components/list-controls';
import { UserNames } from '../../components/user-names';
import { UserSelector } from '../../components/user-selector';
import { WorkScheduleBoard } from '../../components/work-schedule-board';
import { DutyCalendar, memberNames, type DutyShift } from './duty-calendar';

export default function Page() {
  const { t, locale } = useTranslation();
  const antdLocale = locale.toLowerCase().startsWith('zh') ? zhCN : enUS;
  const user = useContext(UserInfoContext);
  const username = user?.loading ? '' : user?.username;
  const [scope, setScope] = useState('all');
  const [view, setView] = useState<'list' | 'calendar'>('list');
  const [date, setDate] = useState(() => dayjs());

  return <WorkScheduleBoard kind="duties" title={t('itsm.workSchedule.dutySchedules')} columns={[
    { title: t('itsm.duty.scheduleDate'), dataIndex: 'day', key: 'day', render: (day: string | null) => day || '—' },
    { title: t('itsm.duty.staff'), dataIndex: 'members', key: 'members',
      render: (members: unknown) => <UserNames names={memberNames(members)} /> },
  ]} view={{
    key: scope,
    leading: <ItsmListTabs activeKey={scope} onChange={setScope} items={[
      { key: 'all', label: t('itsm.duty.allSchedules') },
      { key: 'mine', label: t('itsm.duty.mySchedules'), disabled: !username },
    ]} />,
    filters: <Segmented<'list' | 'calendar'> aria-label={t('itsm.duty.view')} value={view} onChange={setView}
      options={[{ label: t('itsm.duty.list'), value: 'list' }, { label: t('itsm.duty.calendar'), value: 'calendar' }]} />,
    includes: scope === 'mine' ? (shift: DutyShift) => Boolean(username && memberNames(shift.members).includes(username)) : undefined,
    newDraft: {
      ...(view === 'calendar' ? { day: date.format('YYYY-MM-DD') } : {}),
      ...(scope === 'mine' && username ? { members: [username] } : {}),
    },
    render: view === 'calendar' ? options => <DutyCalendar {...options} date={date} onChange={setDate} /> : undefined,
  }}
    toDraft={(row?: DutyShift) => ({ name: row?.name ?? '', day: row?.day ?? '', members: memberNames(row?.members) })}
    validateFields={draft => ({
      ...(draft.day ? {} : { day: t('itsm.duty.dateRequired') }),
      ...(draft.members.length ? {} : { members: t('itsm.duty.staffRequired') }),
    })}
    toPayload={draft => draft}
    searchValues={row => [row.day ?? '', ...memberNames(row.members)]}
    renderFields={(draft, setDraft, errors) => <>
      <FieldRow label={t('itsm.duty.scheduleDate')} required error={errors.day}><DatePicker locale={antdLocale} aria-label={t('itsm.duty.scheduleDate')} status={errors.day ? 'error' : undefined} className="w-full" value={draft.day ? dayjs(draft.day) : null}
        styles={{ popup: { root: { zIndex: 1350 } } }}
        onChange={value => setDraft({ ...draft, day: value ? value.format('YYYY-MM-DD') : '' })} /></FieldRow>
      <FieldRow label={t('itsm.duty.staff')} required error={errors.members}><UserSelector ariaLabel={t('itsm.duty.staff')} status={errors.members ? 'error' : undefined} value={draft.members}
        onChange={members => setDraft({ ...draft, members })} /></FieldRow>
    </>} />;
}
