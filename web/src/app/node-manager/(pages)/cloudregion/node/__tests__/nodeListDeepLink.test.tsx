import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  locatedCollectorDetail,
  nodeDetailPanel,
  nodeLocateFilters,
  nodeRowForDetail,
  telegrafFocusName,
  useNodeListDeepLink,
} from '../nodeListDeepLink';

afterEach(() => {
  cleanup();
});

function Harness({
  panel,
  rows,
  openDetail,
}: {
  panel: string | null;
  rows: Array<{ id: string }> | undefined;
  openDetail: (row: { id: string }, panel: 'log' | 'config') => void;
}) {
  useNodeListDeepLink({
    nodeId: 'n1',
    panel,
    rows,
    openDetail,
  });
  return null;
}

describe('node list deep link', () => {
  it('panel=log 只给 id 匹配的行打开日志页签', () => {
    const openDetail = vi.fn();
    const { rerender } = render(
      <Harness panel="log" rows={[{ id: 'other' }]} openDetail={openDetail} />
    );
    expect(openDetail).not.toHaveBeenCalled();
    expect(nodeRowForDetail([{ id: 'other' }], 'n1')).toBeNull();

    rerender(<Harness panel="log" rows={[{ id: 'other' }, { id: 'n1' }]} openDetail={openDetail} />);
    expect(openDetail).toHaveBeenCalledTimes(1);
    expect(openDetail.mock.calls[0][0]).toEqual({ id: 'n1' });
    expect(openDetail.mock.calls[0][1]).toBe('log');
    expect(locatedCollectorDetail('log')).toEqual({
      detailTab: 'log',
      focusCollectorName: 'Telegraf',
    });
    expect(telegrafFocusName([{ name: 'telegraf' }, { collector_name: 'node_exporter' }])).toBe('telegraf');

    rerender(<Harness panel="log" rows={[{ id: 'n1' }]} openDetail={openDetail} />);
    expect(openDetail).toHaveBeenCalledTimes(1);
  });

  it('没有 panel 时不打开详情，也不打开操作框', () => {
    const openDetail = vi.fn();
    render(<Harness panel={null} rows={[{ id: 'n1' }]} openDetail={openDetail} />);
    expect(nodeDetailPanel(null)).toBeNull();
    expect(nodeDetailPanel('start')).toBeNull();
    expect(openDetail).not.toHaveBeenCalled();
    expect(nodeLocateFilters('172.19.0.4')).toEqual({
      ip: [{ lookup_expr: 'icontains', value: '172.19.0.4' }],
    });
    expect(locatedCollectorDetail('config')).toEqual({
      detailTab: 'config',
      focusCollectorName: undefined,
    });
    expect(nodeDetailPanel('status')).toBe('config');
  });
});