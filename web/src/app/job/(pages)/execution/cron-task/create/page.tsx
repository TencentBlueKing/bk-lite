'use client';

import { useState } from 'react';
import { useTranslation } from '@/utils/i18n';
import { useUserInfoContext } from '@/context/userInfo';
import { createDefaultExecutionName } from '@/app/job/utils/execution-name';
import CronTaskEditor from '../CronTaskEditor';

export default function CreateCronTaskPage() {
  const { t } = useTranslation();
  const { selectedGroup } = useUserInfoContext();
  const [defaultTaskName] = useState(() => createDefaultExecutionName(t('job.scheduledTask')));

  return (
    <CronTaskEditor mode="create" selectedGroup={selectedGroup} defaultTaskName={defaultTaskName}>
      <h2 className="text-base font-medium m-0 mb-1 text-[var(--color-text-1)]">
        {t('job.createTask')}
      </h2>
      <p className="text-sm m-0 text-[var(--color-text-3)]">
        {t('job.createTaskDesc')}
      </p>
    </CronTaskEditor>
  );
}
