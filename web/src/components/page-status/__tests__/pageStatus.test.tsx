import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import PageStatus from '../index';

vi.mock('next/image', () => ({
  default: ({
    src,
    alt,
    width,
    height,
    className,
  }: {
    src: string;
    alt: string;
    width: number;
    height: number;
    className?: string;
  }) => (
    <img src={src} alt={alt} width={width} height={height} className={className} />
  ),
}));

vi.mock('next/link', () => ({
  default: ({
    href,
    children,
    className,
  }: {
    href: string;
    children: React.ReactNode;
    className?: string;
  }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));

afterEach(() => {
  cleanup();
});

describe('PageStatus', () => {
  it('keeps the status block centered with a readable code and a proportional illustration', () => {
    const { container } = render(
      <PageStatus
        code="403"
        title="您没有权限访问此页面"
        actionHref="/"
        actionLabel="返回首页"
        imageAlt="403 No Permission"
      />,
    );

    const root = container.firstElementChild;
    expect(root?.className).toContain('items-center');
    expect(root?.className).toContain('justify-center');
    expect(root?.className).toContain('h-full');
    expect(root?.className).toContain('flex-1');
    expect(root?.className).not.toContain('100vh');

    const code = screen.getByText('403');
    expect(code.className).toContain('text-[72px]');
    expect(code.className).not.toContain('4rem');
    expect(code.className).not.toContain('font-mono');

    const title = screen.getByText('您没有权限访问此页面');
    expect(title.className).toContain('text-[18px]');

    const action = screen.getByRole('link', { name: '返回首页' });
    expect(action.className).toContain('text-[18px]');
    expect(action.className).toContain('var(--color-link)');

    const image = screen.getByAltText('403 No Permission');
    expect(image.getAttribute('width')).toBe('313');
    expect(image.getAttribute('height')).toBe('428');
    expect(image.className).toContain('h-[400px]');
    expect(image.className).toContain('w-auto');
  });
});
