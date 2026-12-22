import React, { type ReactNode } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import Ping from '../../ping';
import Tcp from '../../tcp';
import Website from '../../website';
import type { SimpleDashboardConfig } from '../simple-dashboard-core';

vi.mock('../simple-dashboard-core', () => ({
  useSimpleDashboardData: (config: SimpleDashboardConfig) => ({
    chartPanels: [],
    ringPanels: config.ringPanels?.map((panel) => ({
      panel,
      data: [],
      isEmpty: true,
      emptyDescription: panel.emptyDescription
    }))
  })
}));

vi.mock('../dashboard-components', () => ({
  DashboardShell: ({ dashboardContent }: { dashboardContent: ReactNode }) => dashboardContent,
  DashboardSectionLabel: ({ children }: { children: ReactNode }) => children,
  FlexiblePanelSection: ({ children }: { children: ReactNode }) => children,
  KpiSection: () => null,
  useFilteredSummaryCards: () => []
}));

vi.mock('../../../shared/widgets', () => import('../../../shared/widgets/ring-chart-panel'));
vi.mock('../../../shared/widgets/useECharts', () => ({ useECharts: () => ({ containerRef: null }) }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback ?? key })
}));

afterEach(cleanup);

it.each([
  { Dashboard: Ping, label: '当前窗口无 Ping 探测结果码样本' },
  { Dashboard: Tcp, label: '当前窗口无 TCP 探测结果码样本' },
  { Dashboard: Website, label: '当前窗口无探测结果码样本' },
  { Dashboard: Website, label: '当前窗口无 HTTP 状态码（失败可能发生在建连/TLS/超时阶段，或尚未采集到状态码）' }
])('preserves the probe explanation "$label"', ({ Dashboard, label }) => {
  render(<Dashboard />);
  expect(screen.getByText(label)).toBeTruthy();
});
