import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { NetworkTraceLink } from '@/app/rum/sessions/ui/network-trace-link';

vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

describe('NetworkTraceLink', () => {
  it('does not render a link when traceId is empty, blank, or null', () => {
    const { rerender } = render(<NetworkTraceLink traceId="" />);
    expect(screen.queryByRole('link')).toBeNull();
    rerender(<NetworkTraceLink traceId="   " />);
    expect(screen.queryByRole('link')).toBeNull();
    rerender(<NetworkTraceLink traceId={null} />);
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('shows the full trace id and links to the APM trace page', () => {
    render(<NetworkTraceLink traceId="00112233445566778899aabbccddeeff" />);
    const link = screen.getByRole('link', { name: 'Trace: 00112233445566778899aabbccddeeff' });
    expect(link.getAttribute('href')).toBe('/apm/explore/traces/00112233445566778899aabbccddeeff');
  });

  it('uses the trimmed trace id in both the label and the address', () => {
    render(<NetworkTraceLink traceId="  00112233445566778899aabbccddeeff  " />);
    const link = screen.getByRole('link', { name: 'Trace: 00112233445566778899aabbccddeeff' });
    expect(link.getAttribute('href')).toBe('/apm/explore/traces/00112233445566778899aabbccddeeff');
  });
});
