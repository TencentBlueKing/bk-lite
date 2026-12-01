import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import SnippetTabs from '../applications/ui/snippet-tabs';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (_key: string, fallback?: string) => fallback || _key }),
}));

const labels = { cdn: 'CDN（推荐）', npm: 'NPM', react: 'React', generic: '通用框架' };

describe('SnippetTabs', () => {
  it('opens on CDN and hides the advanced panel when a tab has no advanced snippet', () => {
    render(
      <SnippetTabs
        codeByTab={{ cdn: '<script cdn></script>', npm: 'npm main', react: 'react main', generic: 'generic main' }}
        advancedByTab={{ cdn: '', npm: 'npm overrides', react: 'react overrides', generic: 'generic overrides' }}
        labels={labels}
      />,
    );

    const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent);
    expect(tabs).toEqual(['CDN（推荐）', 'NPM', 'React', '通用框架']);
    expect(screen.getByText('<script cdn></script>')).toBeTruthy();
    expect(screen.queryByText('高级，版本锁定与自定义路由名')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: 'NPM' }));
    expect(screen.getByText('npm main')).toBeTruthy();
    expect(screen.getByText('高级，版本锁定与自定义路由名')).toBeTruthy();
  });
});
