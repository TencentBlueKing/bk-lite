import { fireEvent, render, screen } from '@testing-library/react';
import { IntlProvider } from 'react-intl';
import { describe, expect, it, vi } from 'vitest';
import { DigestTabFill, DigestToolbar, compareNumber, readColumnSort, sortDigestRows } from '../database-digest-table';

const rows = [{ id: 'missing', value: null }, { id: 'one', value: 1 }, { id: 'two', value: 2 }];

describe('database digest shared UI', () => {
  it('keeps descending numeric order and missing values last', () => {
    expect(sortDigestRows(rows, { key: 'value', order: 'descend' }, (row) => row.value).map((row) => row.id))
      .toEqual(['two', 'one', 'missing']);
    expect(compareNumber(null, 1)).toBeLessThan(0);
    expect(readColumnSort({ columnKey: 'value', order: 'ascend' })).toEqual({ key: 'value', order: 'ascend' });
  });

  it('keeps database-specific loading markers', () => {
    const { container, rerender } = render(<DigestTabFill loading title="空" loadingAttribute="data-digest-state" />);
    expect(container.querySelector('[data-digest-state="loading"]')).toBeTruthy();
    rerender(<DigestTabFill loading title="空" loadingAttribute="data-postgres-digest" />);
    expect(container.querySelector('[data-postgres-digest="loading"]')).toBeTruthy();
  });

  it('keeps the search and CSV controls in the table toolbar', () => {
    const onQueryChange = vi.fn();
    render(
      <IntlProvider locale="zh">
        <DigestToolbar
          query=""
          onQueryChange={onQueryChange}
          placeholder="搜索语句"
          hostName="db"
          slug="statements"
          columns={[]}
          rows={[]}
        />
      </IntlProvider>
    );
    fireEvent.change(screen.getByRole('textbox', { name: '搜索语句' }), { target: { value: 'select' } });
    expect(onQueryChange).toHaveBeenCalledWith('select');
    expect(screen.getByRole('button', { name: /导出 CSV/ })).toBeTruthy();
  });
});
