import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { TraceLinkNotice, traceLinkState } from '@/app/rum/applications/ui/trace-link-live';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (_key: string, fallback?: string) => fallback || _key }),
}));

describe('trace link live status', () => {
  it('keeps only the four observed states', () => {
    expect(traceLinkState('linked')).toBe('linked');
    expect(traceLinkState('unlinked')).toBe('unlinked');
    expect(traceLinkState('no_traffic')).toBe('no_traffic');
    expect(traceLinkState('missing')).toBe('unknown');
    expect(traceLinkState(undefined)).toBe('unknown');
  });

  it('shows ingested linking separately from the snippet switch', () => {
    render(<TraceLinkNotice state="linked" />);
    expect(screen.getByText('线上已关联')).toBeTruthy();
    expect(screen.getByText('最近 1 小时已有网络请求带上调用链。这是已上报的数据，不是下面这个开关。')).toBeTruthy();
  });

  it('tells the user there is nothing to judge when traffic is absent', () => {
    render(<TraceLinkNotice state="no_traffic" />);
    expect(screen.getByText('还没有请求')).toBeTruthy();
    expect(screen.getByText('最近 1 小时还没有网络请求，还不能判断页面有没有关联。')).toBeTruthy();
  });
});
