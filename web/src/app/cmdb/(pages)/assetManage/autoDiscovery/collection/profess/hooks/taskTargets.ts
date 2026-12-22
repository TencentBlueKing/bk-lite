import type { CollectTask } from '@/app/cmdb/types/autoDiscovery';
import type { BaseTaskRef } from '../components/baseTask';
import type { useCollectionTask } from '../components/collectionTaskForm';

type TaskEditor = Pick<
  ReturnType<typeof useCollectionTask>,
  'editId' | 'form' | 'baseRef' | 'fetchTaskDetail'
>;
type RestoreFields = (values: CollectTask, copy: boolean, ipRange?: string[]) => Record<string, unknown>;

export function formatRangeOrAssets(selection: BaseTaskRef, values: Record<string, any>) {
  if (selection?.collectionType === 'ip') {
    const ipRange = values.ipRange?.length ? values.ipRange : undefined;
    return { ip_range: ipRange.join('-'), instances: [] };
  }
  return { ip_range: '', instances: selection?.selectedData || [] };
}

export function restoreRangeOrAssets(
  selection: BaseTaskRef,
  saved: CollectTask,
  source: 'host' | 'asset' = 'asset',
) {
  const ipRange = saved.ip_range?.split('-');
  if (saved.ip_range?.length) {
    selection?.initCollectionType(ipRange, 'ip');
  } else {
    selection?.initCollectionType(saved.instances, source);
  }
  return ipRange;
}

export async function initializeRangeTask(
  { editId, form, fetchTaskDetail, baseRef }: TaskEditor,
  copy: CollectTask | null,
  defaults: Record<string, unknown>,
  restore: RestoreFields,
) {
  if (!copy && !editId) {
    form.setFieldsValue(defaults);
    return;
  }
  const saved = copy || await fetchTaskDetail(editId!);
  const ipRange = restoreRangeOrAssets(baseRef.current, saved);
  form.setFieldsValue(restore(saved, Boolean(copy), ipRange));
}

// 配置文件和证书只从已录入的资产中选择，新建时也要显式切到资产模式。
export async function initializeAssetTask(
  { editId, form, fetchTaskDetail, baseRef }: TaskEditor,
  copy: CollectTask | null,
  defaults: Record<string, unknown>,
  restore: RestoreFields,
) {
  if (!copy && !editId) {
    baseRef.current?.initCollectionType([], 'asset');
    form.setFieldsValue(defaults);
    return;
  }
  const saved = copy || await fetchTaskDetail(editId!);
  if (!saved) return;
  baseRef.current?.initCollectionType(saved.instances, 'asset');
  form.setFieldsValue(restore(saved, Boolean(copy)));
}
