import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import FieldBindingTable from '../fieldBindingTable';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }) });
});
afterEach(() => cleanup());

it('作业参数下拉不出现转工单新增字段', async () => {
  render(<FieldBindingTable
    scriptParams={[{ name: 'host', label: '主机' }]}
    value={[{ name: 'host', from: 'field', value: 'title' }]}
  />);
  fireEvent.mouseDown(screen.getAllByRole('combobox')[1]);
  expect((await screen.findAllByText('标题')).length).toBeGreaterThan(0);
  for (const label of ['告警等级', '告警开始时间', '告警结束时间', 'level_name', 'first_event_time', 'closed_at', 'push_source_ids']) {
    expect(screen.queryByText(label)).toBeNull();
  }
});
