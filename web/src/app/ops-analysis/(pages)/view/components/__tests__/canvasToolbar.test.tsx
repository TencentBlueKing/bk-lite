import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import CanvasToolbar from '../canvasToolbar';

vi.mock('@/components/icon', () => ({ default: () => null }));
vi.mock('@/components/permission', () => ({
  default: ({ children }: React.PropsWithChildren) => children,
}));
vi.mock('@/components/time-selector', () => ({ default: () => <span>refresh</span> }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

afterEach(cleanup);

const props = {
  chartTheme: { panelBg: '', panelBorderColor: '' },
  exporting: false,
  isFullscreen: false,
  editing: false,
  saving: false,
  onRefresh: vi.fn(),
  onToggleFullscreen: vi.fn(),
  onExportPdf: vi.fn(),
  onOpenFilterConfig: vi.fn(),
  onAdd: vi.fn(),
  onToggleEditMode: vi.fn(),
  onCancelEdit: vi.fn(),
  onSave: vi.fn(),
  onOpenShare: vi.fn(),
  onOpenSubscriptions: vi.fn(),
};

describe('CanvasToolbar', () => {
  it('uses report edit permission independently of dashboard selection', () => {
    const selected = {
      id: '1',
      name: 'report',
      type: 'report' as const,
      data_id: '1',
      permissions: ['View', 'Operate'],
    };
    const { rerender } = render(
      <CanvasToolbar {...props} kind="report" canEnterEdit selected={selected} />,
    );
    const edit = () => screen.getByRole('button', { name: 'common.edit' }) as HTMLButtonElement;
    expect(edit().disabled).toBe(false);
    rerender(
      <CanvasToolbar {...props} kind="report" canEnterEdit={false} selected={selected} />,
    );
    expect(edit().disabled).toBe(true);
    rerender(<CanvasToolbar {...props} kind="dashboard" onOpenAddGroup={vi.fn()} />);
    expect(screen.queryByRole('button', { name: 'common.edit' })).toBeNull();
  });

  it('keeps group and history controls exclusive to dashboards', () => {
    const onOpenAddGroup = vi.fn();
    const { rerender } = render(
      <CanvasToolbar {...props} kind="dashboard" editing onOpenAddGroup={onOpenAddGroup} />
    );
    fireEvent.click(screen.getByText('dashboard.groupShort'));
    expect(onOpenAddGroup).toHaveBeenCalledOnce();
    expect(screen.getByLabelText<HTMLButtonElement>('dashboard.redo').disabled).toBe(true);
    rerender(<CanvasToolbar {...props} kind="report" editing canEnterEdit />);
    expect(screen.queryByText('dashboard.groupShort')).toBeNull();
    expect(screen.queryByLabelText('dashboard.redo')).toBeNull();
    fireEvent.click(screen.getByText('opsAnalysis.report.componentShort'));
    expect(props.onAdd).toHaveBeenCalledOnce();
  });

  it('keeps share on a view-only canvas and hides edit', () => {
    render(
      <CanvasToolbar
        {...props}
        kind="dashboard"
        onOpenAddGroup={vi.fn()}
        selected={{
          id: '1',
          name: 'view-only',
          type: 'dashboard',
          data_id: '1',
          permissions: ['View'],
        }}
      />,
    );
    expect(screen.getByRole('img', { name: 'share-alt' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'common.edit' })).toBeNull();
  });

  it('exposes only refresh and fullscreen in a shared view even if editing is set', () => {
    render(<CanvasToolbar {...props} kind="report" editing shareMode canEnterEdit />);
    expect(screen.getByText('refresh')).toBeTruthy();
    expect(screen.getAllByRole('button')).toEqual([screen.getByLabelText('common.fullscreen')]);
  });
});
