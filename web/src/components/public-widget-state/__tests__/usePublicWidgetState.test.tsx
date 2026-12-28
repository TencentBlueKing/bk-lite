import React, { useEffect } from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { HandledRequestError } from '@/utils/request';
import { usePublicWidgetState } from '../index';

function Probe({
  reason,
  manualError,
}: {
  reason?: unknown;
  manualError?: string;
}) {
  const widget = usePublicWidgetState((key) => key, 'monitor.views.publicWidgetNotFound');

  useEffect(() => {
    widget.begin();
    if (manualError) {
      widget.setError(manualError);
    } else if (reason !== undefined) {
      widget.fail(reason);
    }
    widget.finish();
  }, [manualError, reason]);

  if (widget.loading || widget.error) {
    return widget.renderStatus();
  }
  return <div>ready</div>;
}

afterEach(() => {
  cleanup();
});

describe('usePublicWidgetState', () => {
  it('shows not-found copy without retry for Error(not_found)', async () => {
    render(<Probe reason={new Error('not_found')} />);
    await waitFor(() => {
      expect(screen.getByText('monitor.views.publicWidgetNotFound')).toBeTruthy();
    });
    expect(screen.queryByRole('button', { name: 'common.retry' })).toBeNull();
    expect(screen.queryByText('common.loadFailed')).toBeNull();
  });

  it('keeps retry for HTTP 404, 403, and generic failures', async () => {
    const { rerender } = render(
      <Probe reason={new HandledRequestError('missing', { status: 404 })} />,
    );
    await waitFor(() => {
      expect(screen.getByText('monitor.views.publicWidgetNotFound')).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: 'common.retry' })).toBeTruthy();

    rerender(<Probe reason={new HandledRequestError('denied', { status: 403 })} />);
    await waitFor(() => {
      expect(screen.getByText('common.noAuth')).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: 'common.retry' })).toBeTruthy();

    rerender(<Probe reason={new Error('network')} />);
    await waitFor(() => {
      expect(screen.getByText('common.loadFailed')).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: 'common.retry' })).toBeTruthy();
  });

  it('keeps retry when callers set a load-failed message directly', async () => {
    render(<Probe manualError="common.loadFailed" />);
    await waitFor(() => {
      expect(screen.getByText('common.loadFailed')).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: 'common.retry' })).toBeTruthy();
  });
});
