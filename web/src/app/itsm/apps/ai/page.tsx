'use client';

import { ResourceBoard } from '../../components/resource-board';
import { useTranslation } from '@/utils/i18n';

export default function Page() {
  const { t } = useTranslation();
  return <ResourceBoard title={t('itsm.resourceBoard.aiSettings')} kind="ai" fields={['name', 'kind', 'prompt']} />;
}
