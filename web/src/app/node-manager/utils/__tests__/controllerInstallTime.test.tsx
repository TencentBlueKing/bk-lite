import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { asControllerInstallInstant } from '../installerProgress';

vi.mock('next-auth/react', () => ({
  useSession: () => ({
    data: { user: { timezone: 'Asia/Shanghai' } }
  })
}));

describe('controller install time', () => {
  it('treats an offset-less installer timestamp as UTC before the user timezone conversion', () => {
    const { result } = renderHook(() => useLocalizedTime());
    const convert = (value: string) =>
      result.current.convertToLocalizedTime(asControllerInstallInstant(value));

    expect(convert('2026-08-21T02:15:00')).toBe('2026-08-21 10:15:00');
    expect(convert('2026-08-21T02:15:00Z')).toBe('2026-08-21 10:15:00');
    expect(convert('2026-08-21T02:15:00+00:00')).toBe('2026-08-21 10:15:00');
  });
});
