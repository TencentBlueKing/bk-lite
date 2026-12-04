import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ChartLegend from '@/app/ops-analysis/components/chartLegend';

afterEach(cleanup);

describe('ChartLegend duplicate labels', () => {
  it('toggles one same-named series without hiding the other', () => {
    const onSelectionChange = vi.fn();
    render(
      <ChartLegend
        data={[
          { name: 'main:created', label: 'created', mark: 'line' },
          { name: 'overlay:created', label: 'created', mark: 'bar' },
        ]}
        onSelectionChange={onSelectionChange}
      />,
    );
    const labels = screen.getAllByText('created');
    expect(labels).toHaveLength(2);

    fireEvent.click(labels[1]);
    expect(onSelectionChange).toHaveBeenLastCalledWith({
      'main:created': false,
      'overlay:created': true,
    });
    expect(screen.getAllByText('created')).toHaveLength(2);
  });
});
