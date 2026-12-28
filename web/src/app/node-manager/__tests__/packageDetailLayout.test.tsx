import React from 'react';
import { cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Collector from '@/app/node-manager/(pages)/collector/detail/layout';
import Controller from '@/app/node-manager/(pages)/controller/detail/layout';

const back = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ back }),
  usePathname: () => window.location.pathname,
}));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/sub-layout', () => ({
  default: ({ intro, topSection, children, onBackButtonClick }: any) => (
    <main>{intro}{topSection}{children}<button onClick={onBackButtonClick}>Back</button></main>
  )
}));
vi.mock('@/components/icon', () => ({ default: ({ type }: { type: string }) => <span>{type}</span> }));
vi.mock('@/components/top-section', () => ({ default: ({ content }: { content: string }) => <p>{content}</p> }));
vi.mock('@/components/ellipsis-with-tooltip', () => ({ default: ({ text }: { text: string }) => <span>{text}</span> }));

afterEach(() => {
  cleanup();
  back.mockClear();
  window.history.replaceState({}, '', '/');
});

describe.each([['collector', Collector], ['controller', Controller]] as const)('%s detail', (name, Layout) => {
  it('keeps the package information, icon fallback and back action', () => {
    window.history.replaceState({}, '', '/' + name + '?displayName=Linux&introduction=Demo');
    const view = render(<Layout>Package content</Layout>);
    expect(view.getByText('Linux')).toBeTruthy();
    expect(view.getByText('Demo')).toBeTruthy();
    expect(view.getByText('caijiqizongshu')).toBeTruthy();
    expect(view.getByText('Package content')).toBeTruthy();
    fireEvent.click(view.getByText('Back'));
    expect(back).toHaveBeenCalledOnce();
    window.history.replaceState({}, '', '/' + name + '/other?displayName=Windows&icon=agent');
    view.rerender(<Layout>Package content</Layout>);
    expect(view.getByText('Windows')).toBeTruthy();
    expect(view.getByText('agent')).toBeTruthy();
  });
});
