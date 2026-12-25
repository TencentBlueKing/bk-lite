import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import CatalogScopeSegmented from '../index';

const userInfo = { isSuperUser: true, loading: false };

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => userInfo,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (_key: string, fallback?: string, values?: { count?: number }) => {
      const template = fallback || _key;
      return values?.count == null
        ? template
        : template.replace('{count}', String(values.count));
    },
  }),
}));

afterEach(() => {
  cleanup();
  userInfo.isSuperUser = true;
  userInfo.loading = false;
});

describe('CatalogScopeSegmented appearance', () => {
  it('默认是仅看未归属复选框', () => {
    render(
      <CatalogScopeSegmented unassignedOnly={false} onChange={() => undefined} />,
    );

    expect(screen.getByRole('checkbox', { name: '仅看未归属' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /未归属/ })).toBeNull();
  });

  it('checkbox 形态展示仅看未归属，勾选后回传 true', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <CatalogScopeSegmented
        appearance="checkbox"
        unassignedOnly={false}
        onChange={onChange}
      />,
    );

    expect(screen.queryByRole('button', { name: /未归属/ })).toBeNull();
    await user.click(screen.getByRole('checkbox', { name: '仅看未归属' }));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it('有未归属数量时用括号展示计数', () => {
    render(
      <CatalogScopeSegmented
        unassignedOnly={false}
        onChange={() => undefined}
        count={4}
      />,
    );

    expect(screen.getByRole('checkbox', { name: '仅看未归属（4）' })).toBeTruthy();
    expect(screen.queryByRole('checkbox', { name: '仅看未归属 4' })).toBeNull();
  });
});
