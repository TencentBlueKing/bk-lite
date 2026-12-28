import { useMemo } from 'react';
import { useTranslation } from '@/utils/i18n';

const useCollectorMenuItem = () => {
  const { t } = useTranslation();
  return useMemo(
    () => [
      {
        key: 'edit',
        role: 'Edit',
        title: t('common.edit'),
        config: {
          title: t('node-manager.collector.editCollector'),
          type: 'edit',
        },
      },
    ],
    [t]
  );
};

export { useCollectorMenuItem };
