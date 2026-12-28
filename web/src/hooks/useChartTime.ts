import { useLocalizedTime } from '@/hooks/useLocalizedTime';

const DAY = 24 * 60 * 60;

const axisFormat = (seconds: number) => {
  if (seconds === 0) return 'YYYY-MM-DD HH:mm:ss';
  if (seconds <= DAY) return 'HH:mm:ss';
  if (seconds <= 30 * DAY) return 'MM-DD HH:mm';
  if (seconds <= 365 * DAY) return 'YYYY-MM-DD';
  return 'YYYY-MM';
};

export const useChartTime = (unit: 'seconds' | 'milliseconds') => {
  const { convertToLocalizedTime } = useLocalizedTime();
  const formatTime = (timestamp: number, minTime: number, maxTime: number) => {
    const span = maxTime - minTime;
    const seconds = unit === 'seconds' ? span : span / 1000;
    const time = new Date(unit === 'seconds' ? timestamp * 1000 : timestamp);
    return convertToLocalizedTime(String(time), axisFormat(seconds));
  };
  return { formatTime };
};
