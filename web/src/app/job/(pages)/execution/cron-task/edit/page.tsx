'use client';

import { Suspense } from 'react';
import { Button } from 'antd';
import { ArrowLeftOutlined } from '@ant-design/icons';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import CronTaskEditor, { TaskSkeleton } from '../CronTaskEditor';

function EditCronTaskContent() {
  const { t } = useTranslation();
  const router = useRouter();
  const searchParams = useSearchParams();
  const taskId = Number(searchParams.get('id'));

  return (
    <CronTaskEditor mode="edit" taskId={taskId}>
      <div className="flex items-center gap-2 mb-1">
        <Button
          type="text"
          icon={<ArrowLeftOutlined />}
          onClick={() => router.back()}
          className="p-1!"
        />
        <h2 className="text-base font-medium m-0 text-[var(--color-text-1)]">
          {t('job.editTask')}
        </h2>
      </div>
      <div className="flex items-start gap-2">
        <div className="p-1! invisible">
          <ArrowLeftOutlined />
        </div>
        <p className="text-sm m-0 text-[var(--color-text-3)]">
          {t('job.editTaskDesc')}
        </p>
      </div>
    </CronTaskEditor>
  );
}

export default function EditCronTaskPage() {
  return (
    <Suspense fallback={<TaskSkeleton />}>
      <EditCronTaskContent />
    </Suspense>
  );
}
