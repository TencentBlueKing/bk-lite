export function normalizeAutoRelationTagKey(value: string): string {
  return String(value || '').trim().replace(/[./-]/g, '_');
}

export interface AutoAssociationPairLabelInput {
  src_field_id: string;
  dst_field_id: string;
  dst_tag_key?: string;
}

/** currentSide 'src' shows src = dst[key]; 'dst' swaps field ids for display; key stays on the tag field which is always association dst when dst_tag_key is set. */
export function formatAutoAssociationPairLabel(
  pair: AutoAssociationPairLabelInput,
  currentSide: 'src' | 'dst',
): string {
  const key = pair.dst_tag_key ? `[${pair.dst_tag_key}]` : '';
  if (currentSide === 'dst') {
    return `${pair.dst_field_id}${key} = ${pair.src_field_id}`;
  }
  return `${pair.src_field_id} = ${pair.dst_field_id}${key}`;
}

export interface AutoAssociationFormPair {
  src_field_id: string;
  dst_field_id: string;
}

export interface PairAutoAssociationFieldsInput {
  sourceFieldIds: string[];
  targetFieldIds: string[];
  sourceTypeMap: Map<string, string>;
  targetTypeMap: Map<string, string>;
  currentSide: 'src' | 'dst';
}

export interface PairAutoAssociationFieldsResult {
  hasTypeCountMismatch: boolean;
  pairs: AutoAssociationFormPair[];
}

const ALWAYS_UNSUPPORTED_ATTR_TYPES = new Set(['enum', 'table', 'organization', 'user']);

export function isAutoAssociationAttrSelectable(
  attrType: string,
  role: 'assocSrc' | 'assocDst',
): boolean {
  const type = String(attrType || '');
  if (!type || ALWAYS_UNSUPPORTED_ATTR_TYPES.has(type)) {
    return false;
  }
  if (type === 'tag') {
    return role === 'assocDst';
  }
  return true;
}

function groupFieldIdsByType(
  fieldIds: string[],
  typeMap: Map<string, string>,
): Record<string, string[]> {
  return fieldIds.reduce<Record<string, string[]>>((acc, fieldId) => {
    const attrType = typeMap.get(fieldId);
    if (!attrType) {
      return acc;
    }
    if (!acc[attrType]) {
      acc[attrType] = [];
    }
    acc[attrType].push(fieldId);
    return acc;
  }, {});
}

export function uniquePreserveOrder(ids: string[]): string[] {
  const seen = new Set<string>();
  return ids.filter((id) => {
    if (seen.has(id)) {
      return false;
    }
    seen.add(id);
    return true;
  });
}

export function hydrateAutoAssociationFormFields(
  matchPairs: AutoAssociationPairLabelInput[],
  currentSide: 'src' | 'dst',
): { sourceFieldIds: string[]; targetFieldIds: string[] } {
  const sameTypePairs: AutoAssociationPairLabelInput[] = [];
  const tagPairs: AutoAssociationPairLabelInput[] = [];
  matchPairs.forEach((pair) => {
    if (pair.dst_tag_key) {
      tagPairs.push(pair);
    } else {
      sameTypePairs.push(pair);
    }
  });
  const ordered = [...sameTypePairs, ...tagPairs];
  if (currentSide === 'dst') {
    return {
      sourceFieldIds: uniquePreserveOrder(ordered.map((pair) => pair.dst_field_id)),
      targetFieldIds: uniquePreserveOrder(ordered.map((pair) => pair.src_field_id)),
    };
  }
  return {
    sourceFieldIds: uniquePreserveOrder(ordered.map((pair) => pair.src_field_id)),
    targetFieldIds: uniquePreserveOrder(ordered.map((pair) => pair.dst_field_id)),
  };
}

function leftoverTagStrMismatch(leftoverTagCount: number, leftoverStrCount: number): boolean {
  if (leftoverTagCount === 1) {
    return leftoverStrCount < 1;
  }
  return leftoverStrCount !== leftoverTagCount;
}

function buildLeftoverTagStrPairs(
  leftoverTagIds: string[],
  leftoverStrIds: string[],
  tagOnSource: boolean,
): AutoAssociationFormPair[] {
  if (leftoverTagIds.length === 1) {
    const tagId = leftoverTagIds[0];
    return leftoverStrIds.map((strId) => (
      tagOnSource
        ? { src_field_id: tagId, dst_field_id: strId }
        : { src_field_id: strId, dst_field_id: tagId }
    ));
  }
  return leftoverTagIds.map((tagId, index) => {
    const strId = leftoverStrIds[index];
    return tagOnSource
      ? { src_field_id: tagId, dst_field_id: strId }
      : { src_field_id: strId, dst_field_id: tagId };
  });
}

export function pairAutoAssociationFields(
  input: PairAutoAssociationFieldsInput,
): PairAutoAssociationFieldsResult {
  const sourceFieldIds = uniquePreserveOrder(input.sourceFieldIds);
  const targetFieldIds = uniquePreserveOrder(input.targetFieldIds);
  const { sourceTypeMap, targetTypeMap, currentSide } = input;
  const sourceByType = groupFieldIdsByType(sourceFieldIds, sourceTypeMap);
  const targetByType = groupFieldIdsByType(targetFieldIds, targetTypeMap);
  const sourceTagCount = sourceByType.tag?.length || 0;
  const targetTagCount = targetByType.tag?.length || 0;
  const sourceStrCount = sourceByType.str?.length || 0;
  const targetStrCount = targetByType.str?.length || 0;

  if ((currentSide === 'src' && sourceTagCount > 0) || (currentSide === 'dst' && targetTagCount > 0)) {
    return { hasTypeCountMismatch: true, pairs: [] };
  }

  const allTypes = Array.from(new Set([...Object.keys(sourceByType), ...Object.keys(targetByType)]));
  const hasOtherTypeMismatch = allTypes.some((attrType) => {
    if (attrType === 'str' || attrType === 'tag') {
      return false;
    }
    return (sourceByType[attrType]?.length || 0) !== (targetByType[attrType]?.length || 0);
  });

  const leftoverStrCount = currentSide === 'src'
    ? sourceStrCount - targetStrCount
    : targetStrCount - sourceStrCount;
  const leftoverTagCount = currentSide === 'src' ? targetTagCount : sourceTagCount;
  const hasStrTagMismatch = leftoverStrCount < 0 || leftoverTagStrMismatch(leftoverTagCount, leftoverStrCount);

  if (hasOtherTypeMismatch || hasStrTagMismatch) {
    return { hasTypeCountMismatch: true, pairs: [] };
  }

  const targetQueues = Object.fromEntries(
    Object.entries(targetByType)
      .filter(([attrType]) => attrType !== 'tag')
      .map(([attrType, fieldIds]) => [attrType, [...fieldIds]]),
  ) as Record<string, string[]>;
  const sameTypeAssigned = new Map<string, string>();

  sourceFieldIds.forEach((sourceFieldId) => {
    const attrType = sourceTypeMap.get(sourceFieldId);
    if (!attrType || attrType === 'tag') {
      return;
    }
    const targetFieldId = targetQueues[attrType]?.shift();
    if (targetFieldId) {
      sameTypeAssigned.set(sourceFieldId, targetFieldId);
    }
  });

  const leftoverPairs = currentSide === 'src'
    ? buildLeftoverTagStrPairs(
      [...(targetByType.tag || [])],
      sourceFieldIds.filter((fieldId) => sourceTypeMap.get(fieldId) === 'str' && !sameTypeAssigned.has(fieldId)),
      false,
    )
    : buildLeftoverTagStrPairs(
      sourceFieldIds.filter((fieldId) => sourceTypeMap.get(fieldId) === 'tag'),
      [...(targetQueues.str || [])],
      true,
    );

  const leftoverBySource = leftoverPairs.reduce<Record<string, AutoAssociationFormPair[]>>((acc, pair) => {
    if (!acc[pair.src_field_id]) {
      acc[pair.src_field_id] = [];
    }
    acc[pair.src_field_id].push(pair);
    return acc;
  }, {});
  const leftoverEmitted = new Set<string>();

  const pairs = sourceFieldIds.reduce<AutoAssociationFormPair[]>((acc, sourceFieldId) => {
    const sameTypeTargetId = sameTypeAssigned.get(sourceFieldId);
    if (sameTypeTargetId) {
      acc.push({
        src_field_id: sourceFieldId,
        dst_field_id: sameTypeTargetId,
      });
    }
    if (leftoverEmitted.has(sourceFieldId)) {
      return acc;
    }
    leftoverEmitted.add(sourceFieldId);
    leftoverBySource[sourceFieldId]?.forEach((pair) => {
      acc.push(pair);
    });
    return acc;
  }, []);

  return {
    hasTypeCountMismatch: false,
    pairs,
  };
}

export function toAssociationMatchPairs(
  formPairs: AutoAssociationFormPair[],
  currentSide: 'src' | 'dst',
): AutoAssociationFormPair[] {
  if (currentSide === 'dst') {
    return formPairs.map((pair) => ({
      src_field_id: pair.dst_field_id,
      dst_field_id: pair.src_field_id,
    }));
  }
  return formPairs.map((pair) => ({
    src_field_id: pair.src_field_id,
    dst_field_id: pair.dst_field_id,
  }));
}

export function getAssociationDestAttrType(
  formPair: AutoAssociationFormPair,
  currentSide: 'src' | 'dst',
  sourceTypeMap: Map<string, string>,
  targetTypeMap: Map<string, string>,
): string {
  if (currentSide === 'dst') {
    return sourceTypeMap.get(formPair.src_field_id) || '';
  }
  return targetTypeMap.get(formPair.dst_field_id) || '';
}

export function hasAutoAssociationPairableFields(
  currentAttrs: Array<{ attr_type?: string }>,
  targetAttrs: Array<{ attr_type?: string }>,
  currentSide: 'src' | 'dst',
): boolean {
  const leftRole = currentSide === 'dst' ? 'assocDst' : 'assocSrc';
  const rightRole = currentSide === 'dst' ? 'assocSrc' : 'assocDst';
  const currentTypes = new Set(
    currentAttrs
      .map((field) => String(field.attr_type || ''))
      .filter((attrType) => isAutoAssociationAttrSelectable(attrType, leftRole)),
  );
  const targetTypes = new Set(
    targetAttrs
      .map((field) => String(field.attr_type || ''))
      .filter((attrType) => isAutoAssociationAttrSelectable(attrType, rightRole)),
  );

  for (const attrType of currentTypes) {
    if (attrType === 'tag') {
      if (targetTypes.has('str')) {
        return true;
      }
      continue;
    }
    if (targetTypes.has(attrType)) {
      return true;
    }
    if (attrType === 'str' && targetTypes.has('tag')) {
      return true;
    }
  }
  return false;
}
