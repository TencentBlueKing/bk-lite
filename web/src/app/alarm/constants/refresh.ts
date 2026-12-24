import { useMemo } from 'react';
import { ListItem } from '@/types/index';
import { useTranslation } from '@/utils/i18n';

export const useAlarmFrequencyList = (): ListItem[] => {
  const { t } = useTranslation();
  return useMemo(
    () => [
      { label: t('common.timeSelector.off'), value: 0 },
      { label: '10s', value: 10000 },
      { label: '1m', value: 60000 },
      { label: '5m', value: 300000 },
      { label: '10m', value: 600000 },
    ],
    [t]
  );
};
