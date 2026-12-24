// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import TimeSelector from '@/components/time-selector';
import { useAlarmFrequencyList } from '../refresh';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => (key === 'common.timeSelector.off' ? '关闭' : key),
  }),
}));

beforeEach(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
});

afterEach(cleanup);

const AlarmRefreshSelector = ({
  onFrequenceChange,
}: {
  onFrequenceChange: (frequence: number) => void;
}) => {
  const alarmFrequencyList = useAlarmFrequencyList();
  return (
    <TimeSelector
      onlyRefresh
      customFrequencyList={alarmFrequencyList}
      onFrequenceChange={onFrequenceChange}
    />
  );
};

describe('alarm refresh frequency', () => {
  it('shows 10s in the dropdown and reports 10000ms when selected', () => {
    const onFrequenceChange = vi.fn();
    const { container } = render(
      <AlarmRefreshSelector onFrequenceChange={onFrequenceChange} />,
    );

    fireEvent.mouseDown(container.querySelector('.ant-select-selector')!);

    expect(screen.getByText('10s')).toBeTruthy();
    expect(screen.getByText('1m')).toBeTruthy();
    expect(screen.getByText('5m')).toBeTruthy();
    expect(screen.getByText('10m')).toBeTruthy();

    fireEvent.click(screen.getByText('10s'));
    expect(onFrequenceChange).toHaveBeenCalledWith(10000);
  });
});
