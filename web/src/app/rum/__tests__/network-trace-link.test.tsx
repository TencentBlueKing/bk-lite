import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { NetworkTraceLink } from '@/app/rum/sessions/ui/network-trace-link';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (_key: string, fallback?: string) => fallback || _key }),
}));

vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

describe('NetworkTraceLink', () => {
  it('does not render a link when traceId is empty', () => {
    const { rerender } = render(<NetworkTraceLink traceId="" />);
    expect(screen.queryByText('调用链')).toBeNull();
    rerender(<NetworkTraceLink traceId="   " />);
    expect(screen.queryByText('调用链')).toBeNull();
    rerender(<NetworkTraceLink traceId={null} />);
    expect(screen.queryByText('调用链')).toBeNull();
  });

  it('links a propagated trace id to the APM trace page', () => {
    render(<NetworkTraceLink traceId="00112233445566778899aabbccddeeff" />);
    const link = screen.getByRole('link', { name: '调用链' });
    expect(link.getAttribute('href')).toBe('/apm/explore/traces/00112233445566778899aabbccddeeff');
  });
});
