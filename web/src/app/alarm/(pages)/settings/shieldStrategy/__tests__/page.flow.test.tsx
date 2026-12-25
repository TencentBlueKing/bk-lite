import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import zh from '@/app/alarm/locales/zh.json';
import ShieldStrategy from '../page';

const api = vi.hoisted(() => ({
  getShieldList: vi.fn(),
  deleteShield: vi.fn(),
  patchShield: vi.fn(),
  createShield: vi.fn(),
  updateShield: vi.fn(),
}));

function translate(key: string, defaultMessage?: string, values?: Record<string, unknown>): string {
  const value = key.split('.').reduce<unknown>((current, part) => {
    if (current && typeof current === 'object' && part in current) {
      return (current as Record<string, unknown>)[part];
    }
    return undefined;
  }, zh);
  const text = typeof value === 'string' ? value : (defaultMessage || key);
  if (!values) return text;
  return text.replace(/\{(\w+)\}/g, (match, name: string) => (
    values[name] == null ? match : String(values[name])
  ));
}

vi.mock('@/app/alarm/api/settings', () => ({ useSettingApi: () => api }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: translate }) }));
vi.mock('@/app/alarm/context/common', () => ({
  useCommon: () => ({
    userList: [
      { id: '1', username: 'alice', display_name: '陈永' },
      { id: '2', username: 'bob', display_name: '鲍勃' },
    ],
  }),
}));
vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({ convertToLocalizedTime: (value: string) => value }),
}));
vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({ hasPermission: () => true }),
}));

const rows = [
  {
    id: 1,
    name: 'fdsda',
    created_by: 'alice',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'outside',
    match_type: 'all',
    match_rules: [],
    suppression_time: {
      type: 'month',
      week_month: [1, 3, 6, 5, 2, 28, 30, 31, 26, 24],
      start_time: '02:00:00',
      end_time: '23:59:59',
    },
  },
  {
    id: 2,
    name: 'assa',
    created_by: 'alice',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'outside',
    match_type: 'all',
    match_rules: [],
    suppression_time: {
      type: 'week',
      week_month: [5, 3],
      start_time: '03:00:02',
      end_time: '23:59:59',
    },
  },
  {
    id: 3,
    name: 'ces2',
    created_by: 'bob',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'shielding',
    match_type: 'all',
    match_rules: [],
    suppression_time: {
      type: 'one',
      start_time: '2026-10-21 00:00:00',
      end_time: '2026-11-21 23:59:59',
    },
  },
  {
    id: 4,
    name: '测试11',
    created_by: 'alice',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'shielding',
    match_type: 'all',
    match_rules: [],
    suppression_time: { type: 'day', start_time: '00:00:00', end_time: '23:57:59' },
  },
  {
    id: 5,
    name: '已停用',
    created_by: 'carol',
    created_at: '2026-10-01T02:00:00Z',
    is_active: false,
    runtime_status: 'disabled',
    match_type: 'all',
    match_rules: [],
    suppression_time: { type: 'day', start_time: '00:00:00', end_time: '23:59:59' },
  },
  {
    id: 6,
    name: '未开始策略',
    created_by: 'bob',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'not_started',
    match_type: 'all',
    match_rules: [],
    suppression_time: {
      type: 'one',
      start_time: '2026-12-01 00:00:00',
      end_time: '2026-12-02 00:00:00',
    },
  },
  {
    id: 7,
    name: '已结束策略',
    created_by: 'bob',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'expired',
    match_type: 'all',
    match_rules: [],
    suppression_time: {
      type: 'one',
      start_time: '2020-01-01 00:00:00',
      end_time: '2020-01-02 00:00:00',
    },
  },
  {
    id: 8,
    name: '非证券交易日',
    created_by: 'alice',
    created_at: '2026-10-01T02:00:00Z',
    is_active: true,
    runtime_status: 'outside',
    match_type: 'all',
    match_rules: [],
    suppression_time: {
      windows: [
        { type: 'week', week_month: [6, 7], start_time: '00:00:00', end_time: '23:59:59' },
        { type: 'one', start_time: '2026-10-01 00:00:00', end_time: '2026-10-07 23:59:59' },
        { type: 'one', start_time: '2026-01-01 00:00:00', end_time: '2026-01-03 23:59:59' },
      ],
    },
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  api.getShieldList.mockResolvedValue({ items: rows, count: rows.length });
  api.createShield.mockResolvedValue({ id: 9 });
  api.updateShield.mockResolvedValue({ id: 8 });
});

afterEach(cleanup);

describe('屏蔽策略列表和详情', () => {
  it('把创建人、启用状态、当前结果和生效时间分开显示', async () => {
    render(<ShieldStrategy />);

    expect(await screen.findByText('每月 1日,2日,3日,5日,6日,24日,26日,28日,30日,31日 02:00:00 - 23:59:59')).toBeTruthy();
    expect(screen.getByText('每周 星期三,星期五 03:00:02 - 23:59:59')).toBeTruthy();
    expect(screen.getByText('单次 2026-10-21 00:00:00-2026-11-21 23:59:59')).toBeTruthy();
    expect(screen.getByText('每天 00:00:00 - 23:57:59')).toBeTruthy();
    expect(screen.getAllByText('陈永(alice)').length).toBeGreaterThan(0);
    expect(screen.getAllByText('鲍勃(bob)').length).toBeGreaterThan(0);
    expect(screen.getByText('carol')).toBeTruthy();
    expect(screen.getAllByText('屏蔽中').length).toBeGreaterThan(0);
    expect(screen.getAllByText('时段外').length).toBeGreaterThan(0);
    expect(screen.getAllByText('未启用').length).toBeGreaterThan(0);
    expect(screen.getAllByText('已启用').length).toBeGreaterThan(0);
    expect(screen.getByText('未开始')).toBeTruthy();
    expect(screen.getByText('已结束')).toBeTruthy();
    expect(screen.queryByText('生效')).toBeNull();
  });

  it('编辑抽屉展示这条策略的创建人和当前结果', async () => {
    render(<ShieldStrategy />);
    await screen.findByText('ces2');

    const row = screen.getByText('ces2').closest('tr');
    expect(row).toBeTruthy();
    fireEvent.click(within(row as HTMLElement).getByText('common.edit'));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('编辑屏蔽策略 - ces2')).toBeTruthy();
    expect(within(dialog).getByText('创建人')).toBeTruthy();
    expect(within(dialog).getByText('鲍勃(bob)')).toBeTruthy();
    expect(within(dialog).getByText('当前结果')).toBeTruthy();
    expect(within(dialog).getByText('屏蔽中')).toBeTruthy();
    expect(within(dialog).getByText('启用状态')).toBeTruthy();
    expect(within(dialog).getByText('已启用')).toBeTruthy();
  });

  it('旧的单段策略列表不出现等 N 段', async () => {
    render(<ShieldStrategy />);
    await screen.findByText('测试11');

    for (const name of ['fdsda', 'assa', 'ces2', '测试11']) {
      const row = screen.getByText(name).closest('tr') as HTMLElement;
      expect(within(row).queryByText(/等 \d+ 段/)).toBeNull();
      expect(within(row).queryByText('展开')).toBeNull();
    }
  });

  it('多段策略在列表显示第一段和等 N 段，展开后能看到全部', async () => {
    render(<ShieldStrategy />);
    expect(await screen.findByText('非证券交易日')).toBeTruthy();
    expect(screen.getByText('每周 星期六,星期天 00:00:00 - 23:59:59 等 3 段')).toBeTruthy();

    const row = screen.getByText('非证券交易日').closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByText('展开'));
    expect(within(row).getByText('单次 2026-10-01 00:00:00-2026-10-07 23:59:59')).toBeTruthy();
    expect(within(row).getByText('单次 2026-01-01 00:00:00-2026-01-03 23:59:59')).toBeTruthy();
  });

  it('新建抽屉默认一段，可添加第二段，只剩一段时不能删除', async () => {
    render(<ShieldStrategy />);
    await screen.findByText('ces2');
    fireEvent.click(screen.getByText('common.new'));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryAllByRole('button', { name: '删除' })).toHaveLength(0);
    expect(within(dialog).getByText('添加生效时间')).toBeTruthy();
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(1);

    fireEvent.click(within(dialog).getByText('添加生效时间'));
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(2);
    expect(within(dialog).getAllByRole('button', { name: '删除' })).toHaveLength(2);

    fireEvent.click(within(dialog).getAllByRole('button', { name: '删除' })[0]);
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(1);
    expect(within(dialog).queryByRole('button', { name: '删除' })).toBeNull();
  }, 15000);

  it('编辑旧单段策略时回填成一行，保存后仍是单段语义', async () => {
    render(<ShieldStrategy />);
    await screen.findByText('测试11');
    const row = screen.getByText('测试11').closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByText('common.edit'));

    const dialog = await screen.findByRole('dialog');
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(1);
    expect(within(dialog).queryByRole('button', { name: '删除' })).toBeNull();

    fireEvent.click(within(dialog).getByRole('button', { name: /提\s*交/ }));
    await waitFor(() => {
      expect(api.updateShield).toHaveBeenCalled();
    });
    const saved = api.updateShield.mock.calls[0][1].suppression_time;
    expect(saved.type).toBe('day');
    expect(saved.start_time).toBe('00:00:00');
    expect(saved.end_time).toBe('23:57:59');
    expect(saved.windows).toBeUndefined();
  }, 15000);

  it('新建多段策略保存后列表显示第一段和等 N 段', async () => {
    const created = {
      id: 9,
      name: '非证券交易日新建',
      created_by: 'alice',
      created_at: '2026-10-01T02:00:00Z',
      is_active: true,
      runtime_status: 'outside',
      match_type: 'all',
      match_rules: [],
      suppression_time: {
        windows: [
          { type: 'day', week_month: [], start_time: '00:00:00', end_time: '23:59:59' },
          { type: 'day', week_month: [], start_time: '00:00:00', end_time: '23:59:59' },
        ],
      },
    };
    api.getShieldList
      .mockResolvedValueOnce({ items: rows, count: rows.length })
      .mockResolvedValue({ items: [...rows, created], count: rows.length + 1 });

    render(<ShieldStrategy />);
    await screen.findByText('ces2');
    fireEvent.click(screen.getByText('common.new'));

    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByPlaceholderText('common.inputTip'), {
      target: { value: '非证券交易日新建' },
    });
    fireEvent.click(within(dialog).getByText('添加生效时间'));
    fireEvent.click(within(dialog).getByRole('button', { name: /提\s*交/ }));

    await waitFor(() => {
      expect(api.createShield).toHaveBeenCalledWith(expect.objectContaining({
        name: '非证券交易日新建',
        suppression_time: {
          windows: [
            { type: 'day', week_month: [], start_time: '00:00:00', end_time: '23:59:59' },
            { type: 'day', week_month: [], start_time: '00:00:00', end_time: '23:59:59' },
          ],
        },
      }));
    });
    expect(await screen.findByText('非证券交易日新建')).toBeTruthy();
    expect(screen.getByText('每天 00:00:00 - 23:59:59 等 2 段')).toBeTruthy();
  }, 15000);

  it('编辑多段策略时按行回填，保存提交窗口列表', async () => {
    render(<ShieldStrategy />);
    await screen.findByText('非证券交易日');
    const row = screen.getByText('非证券交易日').closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByText('common.edit'));

    const dialog = await screen.findByRole('dialog');
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(3);
    fireEvent.click(within(dialog).getAllByRole('button', { name: '删除' })[2]);
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(2);

    fireEvent.click(within(dialog).getByRole('button', { name: /提\s*交/ }));
    await waitFor(() => {
      expect(api.updateShield).toHaveBeenCalledWith(8, expect.objectContaining({
        suppression_time: {
          windows: [
            { type: 'week', week_month: [6, 7], start_time: '00:00:00', end_time: '23:59:59' },
            { type: 'one', start_time: '2026-10-01 00:00:00', end_time: '2026-10-07 23:59:59' },
          ],
        },
      }));
    });
  }, 15000);

  it('可以把两段分别设成每周和单次，控件仍是原来的下拉和时间范围', async () => {
    render(<ShieldStrategy />);
    await screen.findByText('ces2');
    fireEvent.click(screen.getByText('common.new'));

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByText('添加生效时间'));
    expect(dialog.querySelectorAll('[id^="effective-time-"]')).toHaveLength(2);

    const firstRow = () => dialog.querySelectorAll('[id^="effective-time-"]')[0] as HTMLElement;
    const secondRow = () => dialog.querySelectorAll('[id^="effective-time-"]')[1] as HTMLElement;

    fireEvent.mouseDown(within(firstRow()).getAllByRole('combobox')[0]);
    fireEvent.click(await screen.findByTitle('每周'));
    await waitFor(() => {
      expect(within(firstRow()).getAllByRole('combobox').length).toBeGreaterThan(1);
    });
    fireEvent.mouseDown(within(firstRow()).getAllByRole('combobox')[1]);
    fireEvent.click(await screen.findByTitle('星期六'));
    fireEvent.click(await screen.findByTitle('星期天'));

    fireEvent.mouseDown(within(secondRow()).getAllByRole('combobox')[0]);
    const onceOptions = await screen.findAllByTitle('单次');
    fireEvent.click(onceOptions[onceOptions.length - 1]);
    await waitFor(() => {
      expect(secondRow().querySelector('.ant-picker-range')).toBeTruthy();
    });
    expect(firstRow().querySelector('.ant-picker-range')).toBeTruthy();

    fireEvent.change(within(dialog).getByPlaceholderText('common.inputTip'), {
      target: { value: '混合生效时间' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: /提\s*交/ }));
    await waitFor(() => {
      expect(api.createShield).toHaveBeenCalled();
    });
    const saved = api.createShield.mock.calls[0][0].suppression_time;
    expect(saved.windows).toHaveLength(2);
    expect(saved.windows[0].type).toBe('week');
    expect(saved.windows[0].week_month).toEqual(expect.arrayContaining([6, 7]));
    expect(saved.windows[1].type).toBe('one');
  }, 15000);
});
