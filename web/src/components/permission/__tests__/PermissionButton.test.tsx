import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import PermissionButton from '../PermissionButton';

const auth = vi.hoisted(() => ({ allowed: true, requested: [] as string[][] }));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({
    hasPermission: (permissions: string[]) => {
      auth.requested.push(permissions);
      return auth.allowed;
    },
  }),
}));

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: () => '无权限' }) }));

beforeAll(() => {
  window.matchMedia = vi.fn().mockImplementation((media: string) => ({
    matches: false,
    media,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
});

afterEach(() => {
  cleanup();
  auth.allowed = true;
  auth.requested = [];
});

describe('PermissionButton', () => {
  it('keeps the authorized span, button props, and click behavior', () => {
    const onClick = vi.fn();
    const { container } = render(<PermissionButton permission="Edit" danger onClick={onClick}>编辑</PermissionButton>);
    const button = container.querySelector('button')!;
    expect(button.parentElement?.tagName).toBe('SPAN');
    expect(button.className).toContain('dangerous');
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(auth.requested).toEqual([['Edit']]);
    expect(container.querySelector('div[style*="not-allowed"]')).toBeNull();
  });

  it('keeps the denied wrapper and blocks click propagation', () => {
    auth.allowed = false;
    const onClick = vi.fn();
    const parentClick = vi.fn();
    const { container } = render(<div onClick={parentClick}><PermissionButton permission="Delete" onClick={onClick}>删除</PermissionButton></div>);
    const denied = container.querySelector('div[style*="not-allowed"]');
    expect(denied).not.toBeNull();
    expect(denied?.querySelector('span[style*="pointer-events"] button')).not.toBeNull();
    fireEvent.click(denied!);
    expect(onClick).not.toHaveBeenCalled();
    expect(parentClick).not.toHaveBeenCalled();
  });

  it('rechecks authorization on rerender with the same permission', () => {
    const { rerender, container } = render(<PermissionButton permission="Edit">编辑</PermissionButton>);
    const first = auth.requested[0];
    auth.allowed = false;
    rerender(<PermissionButton permission="Edit">编辑</PermissionButton>);
    expect(auth.requested).toHaveLength(2);
    expect(auth.requested[1]).not.toBe(first);
    expect(container.querySelector('div[style*="not-allowed"]')).not.toBeNull();
  });
});
