import React, { createRef } from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ModalRef } from '@/app/monitor/types';
import { SAMPLE_METRIC_CATALOG } from '../metricCatalogImport';
import MetricImportModal from '../metricImportModal';

const apiMocks = vi.hoisted(() => ({
  importMonitorMetrics: vi.fn()
}));

vi.mock('@/app/monitor/api/integration', () => ({
  default: () => apiMocks
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key
  })
}));

vi.mock('@/components/operate-modal', () => ({
  default: ({
    visible,
    children,
    footer
  }: React.PropsWithChildren<{ visible: boolean; footer?: React.ReactNode }>) =>
    visible ? (
      <div>
        {children}
        {footer}
      </div>
    ) : null
}));

beforeEach(() => {
  apiMocks.importMonitorMetrics.mockResolvedValue({
    dry_run: true,
    created: ['example_up', 'example_value'],
    updated: [],
    skipped: [],
    groups_to_create: ['Base']
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('MetricImportModal', () => {
  it('previews pasted JSON then commits only after confirm', async () => {
    const onSuccess = vi.fn();
    const ref = createRef<ModalRef>();
    const user = userEvent.setup();
    render(
      <MetricImportModal
        ref={ref}
        pluginId={8}
        monitorObject={3}
        onSuccess={onSuccess}
      />
    );

    act(() => {
      ref.current?.showModal({
        type: 'import',
        title: 'import',
        form: {}
      });
    });

    const textarea = await screen.findByPlaceholderText('{"metrics":[]}');
    await user.click(textarea);
    await user.paste(JSON.stringify(SAMPLE_METRIC_CATALOG));
    await user.tab();

    await waitFor(() => {
      expect(apiMocks.importMonitorMetrics).toHaveBeenCalledWith({
        monitor_plugin: 8,
        monitor_object: 3,
        metrics: SAMPLE_METRIC_CATALOG.metrics,
        on_conflict: 'update_custom',
        dry_run: true
      });
    });

    apiMocks.importMonitorMetrics.mockResolvedValueOnce({
      dry_run: false,
      created: ['example_up', 'example_value'],
      updated: [],
      skipped: []
    });

    await user.click(screen.getByText('common.confirm'));

    await waitFor(() => {
      expect(apiMocks.importMonitorMetrics).toHaveBeenLastCalledWith({
        monitor_plugin: 8,
        monitor_object: 3,
        metrics: SAMPLE_METRIC_CATALOG.metrics,
        on_conflict: 'update_custom',
        dry_run: false
      });
      expect(onSuccess).toHaveBeenCalledTimes(1);
    });
  });
});
