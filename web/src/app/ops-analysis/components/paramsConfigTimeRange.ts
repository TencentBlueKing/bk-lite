import dayjs from 'dayjs';
import type { TimeSelectorDefaultValue } from '@/types';

export type { TimeSelectorDefaultValue } from '@/types';

export type TimeValue = number | [number, number];

export const getTimeSelectorDefaultValue = (
  value?: TimeValue | null | '',
): TimeSelectorDefaultValue => {
  if (Array.isArray(value) && value.length === 2) {
    return {
      selectValue: 0,
      rangePickerVaule: [dayjs(value[0]), dayjs(value[1])],
    };
  }

  if (value === null || value === '') {
    return {
      selectValue: null,
      rangePickerVaule: null,
    };
  }

  return {
    selectValue: typeof value === 'number' ? value : 10080,
    rangePickerVaule: null,
  };
};

export const getTimeSelectorKey = (value?: TimeValue | null | ''): string =>
  JSON.stringify(
    value === null || value === ''
      ? { mode: 'empty' }
      : Array.isArray(value)
        ? { mode: 'custom', value }
        : { mode: 'relative', value: typeof value === 'number' ? value : 10080 },
  );
