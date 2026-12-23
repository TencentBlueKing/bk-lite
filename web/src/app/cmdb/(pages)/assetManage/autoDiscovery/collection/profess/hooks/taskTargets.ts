import type { CollectTask } from '@/app/cmdb/types/autoDiscovery';
import type { BaseTaskRef } from '../components/baseTask';
import type { useCollectionTask } from '../components/collectionTaskForm';
import { getCleanupFormValues, getCycleFormValues } from './useTaskForm';

type TaskEditor = Pick<
  ReturnType<typeof useCollectionTask>,
  'editId' | 'form' | 'baseRef' | 'fetchTaskDetail'
>;
type RestoreFields = (values: CollectTask, copy: boolean, ipRange?: string[]) => Record<string, unknown>;

// 任务详情可以覆盖清理默认值。复制时只在这里重置名称，凭据由各协议处理。
export function restoreTaskFields(values: CollectTask, isCopy: boolean) {
  return {
    ...getCleanupFormValues(values),
    ...values,
    taskName: isCopy ? '' : values.name,
    organization: values.team || [],
    accessPointId: values.access_point?.[0]?.id,
  };
}

export function restoreAssetTaskFields(values: CollectTask, isCopy: boolean) {
  return {
    ...getCycleFormValues(values),
    ...restoreTaskFields(values, isCopy),
    ip_precheck: Boolean(values.params?.ip_precheck),
  };
}

type TargetSelection = Pick<BaseTaskRef, 'collectionType' | 'selectedData'>;

export function formatRangeOrAssets(selection: TargetSelection, values: Record<string, any>) {
  if (selection?.collectionType === 'ip') {
    const ipRange = values.ipRange?.length ? values.ipRange : undefined;
    return { ip_range: ipRange.join('-'), instances: [] };
  }
  return { ip_range: '', instances: selection?.selectedData || [] };
}

// 这三种任务允许空 IP 范围。主机资产保留原字段，脚本目标还需要 IP。
export function formatDiscoveryTargets(
  selection: TargetSelection,
  values: Record<string, any>,
  task: 'host' | 'script' | 'hyperv',
) {
  const source = selection?.collectionType || (task === 'hyperv' ? 'ip' : undefined);
  if (source === 'ip') {
    return { ip_range: values.ipRange?.length ? values.ipRange.join('-') : '', instances: [] };
  }
  const instances = selection?.selectedData || [];
  if (task === 'script') {
    return { ip_range: '', instances: instances.map(({ inst_uuid, ip_addr }) => ({ inst_uuid, ip_addr })) };
  }
  if (source === 'host' || task === 'hyperv') {
    return { ip_range: '', instances: instances.map(({ inst_uuid }) => ({ inst_uuid })) };
  }
  return { ip_range: '', instances };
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
