const getAssociationId = (item: unknown): unknown => {
  if (!item || typeof item !== 'object') return undefined;
  return (item as { model_asst_id?: unknown }).model_asst_id;
};

const getAssociationInstanceCount = (item: unknown): number => {
  if (!item || typeof item !== 'object') return 0;
  const counted = (item as { inst_count?: unknown }).inst_count;
  if (typeof counted === 'number') return counted;
  const instances = (item as { inst_list?: unknown }).inst_list;
  return Array.isArray(instances) ? instances.length : 0;
};

export function visibleRelationshipAssociations<T>(
  associations: readonly T[]
): T[] {
  return associations.filter((item) => getAssociationInstanceCount(item) > 0);
}

export interface RelationshipMenuItem {
  text: string;
  value: number;
  model_asst_id: string;
}

export interface RelationshipMenuSection {
  title: string;
  children: RelationshipMenuItem[];
}

interface AssociationTypeLike {
  asst_id?: string;
  asst_name?: string;
}

interface AssociationRecord {
  model_asst_id?: unknown;
  asst_id?: unknown;
  src_model_id?: unknown;
  dst_model_id?: unknown;
  src_model_name?: unknown;
  dst_model_name?: unknown;
}

export function buildRelationshipMenuSections({
  instances,
  assoTypes,
  modelId,
}: {
  instances: readonly unknown[];
  assoTypes: readonly AssociationTypeLike[];
  modelId: string;
}): RelationshipMenuSection[] {
  const grouped = new Map<string, RelationshipMenuItem[]>();

  visibleRelationshipAssociations(instances).forEach((item) => {
    if (!item || typeof item !== 'object') return;
    const record = item as AssociationRecord;
    const associationId = getAssociationId(item);
    if (typeof associationId !== 'string' || !associationId) return;

    const asstId = typeof record.asst_id === 'string' ? record.asst_id : '';
    const title =
      assoTypes.find((type) => type.asst_id === asstId)?.asst_name || '--';
    const text =
      record.dst_model_id === modelId
        ? String(record.src_model_name || record.src_model_id || '')
        : String(record.dst_model_name || record.dst_model_id || '');
    const child: RelationshipMenuItem = {
      model_asst_id: associationId,
      text,
      value: getAssociationInstanceCount(item),
    };

    const existing = grouped.get(title) || [];
    const previous = existing.find((entry) => entry.model_asst_id === associationId);
    if (!previous) {
      existing.push(child);
    } else if (child.value > previous.value) {
      Object.assign(previous, child);
    }
    grouped.set(title, existing);
  });

  return Array.from(grouped.entries())
    .map(([title, children]) => ({ title, children }))
    .filter((section) => section.children.length > 0);
}

export function relationshipTargetModelId(
  item: unknown,
  currentModelId: string,
): string {
  if (!item || typeof item !== 'object') return '';
  const record = item as { src_model_id?: unknown; dst_model_id?: unknown };
  const src = typeof record.src_model_id === 'string' ? record.src_model_id : '';
  const dst = typeof record.dst_model_id === 'string' ? record.dst_model_id : '';
  if (currentModelId && currentModelId === dst) return src;
  return dst;
}

export function uniqueRelationshipTargetModelIds(
  associations: readonly unknown[],
  currentModelId: string,
): string[] {
  const seen = new Set<string>();
  const modelIds: string[] = [];
  associations.forEach((item) => {
    if (getAssociationInstanceCount(item) <= 0) return;
    const targetModelId = relationshipTargetModelId(item, currentModelId);
    if (!targetModelId || seen.has(targetModelId)) return;
    seen.add(targetModelId);
    modelIds.push(targetModelId);
  });
  return modelIds;
}

export const getDefaultExpandedRelationshipKeys = (
  associations: readonly unknown[],
  selectedId?: string,
): string[] => {
  if (selectedId && associations.some((item) => getAssociationId(item) === selectedId && getAssociationInstanceCount(item) > 0)) {
    return [selectedId];
  }
  const first = associations.find((item) => {
    const associationId = getAssociationId(item);
    return typeof associationId === 'string' && getAssociationInstanceCount(item) > 0;
  });
  const associationId = first ? getAssociationId(first) : undefined;
  return typeof associationId === 'string' ? [associationId] : [];
};

export function isAssociationTableLoading(
  groupId: string,
  loadingIds: readonly string[],
  liveRowCount: number,
  renderedRowCount: number,
  refreshing: boolean,
): boolean {
  if (loadingIds.includes(groupId)) return true;
  return refreshing && liveRowCount > 0 && renderedRowCount === 0;
}

export function retainRelationshipExpandedKeys(
  previousKeys: readonly string[],
  allKeys: readonly string[],
  defaultKeys: readonly string[],
  userAdjusted: boolean,
): string[] {
  if (!userAdjusted) return [...defaultKeys];
  const validKeys = new Set(allKeys);
  return previousKeys.filter((key) => validKeys.has(key));
}

export const areAllRelationshipsExpanded = (
  activeKeys: readonly string[],
  allKeys: readonly string[]
): boolean => {
  if (!allKeys.length) return false;
  const activeKeySet = new Set(activeKeys);
  return allKeys.every((key) => activeKeySet.has(key));
};
