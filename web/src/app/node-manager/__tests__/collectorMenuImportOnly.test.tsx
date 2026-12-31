import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useCollectorMenuItem } from '@/app/node-manager/hooks/collector';
import { useControllerMenuItem } from '@/app/node-manager/hooks/controller';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

describe('collector menu import only', () => {
  it('keeps collector edit and drops collector upload, while controller upload remains', () => {
    const collector = renderHook(() => useCollectorMenuItem());
    expect(collector.result.current.map((item) => item.key)).toEqual(['edit']);

    const controller = renderHook(() => useControllerMenuItem());
    expect(controller.result.current.map((item) => item.key)).toEqual(['upload']);
  });
});
