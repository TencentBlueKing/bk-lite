import { useCallback, useEffect, useState } from 'react';
import { message } from 'antd';
import { confirmCentered } from '@/utils/confirmCentered';
import { useTranslation } from '@/utils/i18n';

export function useLinkTask<T>(
  taskId: string,
  getTask: (id: string) => Promise<T>,
  cancelTask: (id: string) => Promise<T>,
) {
  const { t } = useTranslation();
  const [task, setTask] = useState<T | null>(null);
  const [loading, setLoading] = useState(false);

  const loadTask = useCallback(async () => {
    if (!taskId) return;
    setLoading(true);
    try {
      setTask(await getTask(taskId));
    } catch {
      setTask(null);
      message.error(t('ModuleLink.loadFailed'));
    } finally {
      setLoading(false);
    }
  }, [getTask, taskId, t]);

  useEffect(() => {
    void loadTask();
  }, [loadTask]);

  const handleCancel = () => {
    confirmCentered(t, {
      title: t('ModuleLink.cancelConfirm'),
      onOk: async () => {
        setTask(await cancelTask(taskId));
        message.success(t('ModuleLink.cancelled'));
      },
    });
  };

  return { task, setTask, loading, loadTask, handleCancel };
}

interface StatusSection {
  status: string;
  label: string;
  hint?: string;
}

export function groupLinkTaskItems<Item extends { status: string }>(
  sections: readonly StatusSection[],
  items: Item[],
  summary: Record<string, number>,
) {
  return sections.flatMap(({ status, label, hint }) => {
    const rows = items.filter((item) => item.status === status);
    const count = Number(summary[status] ?? rows.length);
    if (!rows.length && !(count > 0)) return [];
    return [{ status, label, hint, rows, count }];
  });
}
