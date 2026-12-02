'use client';

import { DatePicker, Segmented } from 'antd';
import dayjs from 'dayjs';
import { useContext, useState } from 'react';
import { UserInfoContext } from '@/context/userInfo';
import { FieldRow } from '../../components/field-row';
import { ItsmListTabs } from '../../components/list-controls';
import { UserNames } from '../../components/user-names';
import { UserSelector } from '../../components/user-selector';
import { WorkScheduleBoard } from '../../components/work-schedule-board';
import { DutyCalendar, memberNames, type DutyShift } from './duty-calendar';

export default function Page() {
  const user = useContext(UserInfoContext);
  const username = user?.loading ? '' : user?.username;
  const [scope, setScope] = useState('all');
  const [view, setView] = useState<'list' | 'calendar'>('list');
  const [date, setDate] = useState(() => dayjs());

  return <WorkScheduleBoard kind="duties" title="值班排班" columns={[
    { title: '值班日期', dataIndex: 'day', key: 'day', render: (day: string | null) => day || '—' },
    { title: '值班人员', dataIndex: 'members', key: 'members',
      render: (members: unknown) => <UserNames names={memberNames(members)} /> },
  ]} view={{
    key: scope,
    leading: <ItsmListTabs activeKey={scope} onChange={setScope} items={[
      { key: 'all', label: '全部排班' },
      { key: 'mine', label: '我的值班', disabled: !username },
    ]} />,
    filters: <Segmented<'list' | 'calendar'> aria-label="排班视图" value={view} onChange={setView}
      options={[{ label: '列表', value: 'list' }, { label: '月历', value: 'calendar' }]} />,
    includes: scope === 'mine' ? (shift: DutyShift) => Boolean(username && memberNames(shift.members).includes(username)) : undefined,
    newDraft: {
      ...(view === 'calendar' ? { day: date.format('YYYY-MM-DD') } : {}),
      ...(scope === 'mine' && username ? { members: [username] } : {}),
    },
    render: view === 'calendar' ? options => <DutyCalendar {...options} date={date} onChange={setDate} /> : undefined,
  }}
    toDraft={(row?: DutyShift) => ({ name: row?.name ?? '', day: row?.day ?? '', members: memberNames(row?.members) })}
    validateFields={draft => ({
      ...(draft.day ? {} : { day: '请选择值班日期' }),
      ...(draft.members.length ? {} : { members: '请至少选择一名值班人员' }),
    })}
    toPayload={draft => draft}
    searchValues={row => [row.day ?? '', ...memberNames(row.members)]}
    renderFields={(draft, setDraft, errors) => <>
      <FieldRow label="值班日期" required error={errors.day}><DatePicker aria-label="值班日期" status={errors.day ? 'error' : undefined} className="w-full" value={draft.day ? dayjs(draft.day) : null}
        styles={{ popup: { root: { zIndex: 1350 } } }}
        onChange={value => setDraft({ ...draft, day: value ? value.format('YYYY-MM-DD') : '' })} /></FieldRow>
      <FieldRow label="值班人员" required error={errors.members}><UserSelector ariaLabel="值班人员" status={errors.members ? 'error' : undefined} value={draft.members}
        onChange={members => setDraft({ ...draft, members })} /></FieldRow>
    </>} />;
}
