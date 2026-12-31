export interface AssociationEndpointInput {
  srcModelId?: string;
  dstModelId?: string;
  currentModelId: string;
  currentUuid: string;
  peerUuid: string;
}

export interface AssociationEndpoints {
  srcInstUuid: string;
  dstInstUuid: string;
}

export interface AssociationPeerRecord {
  inst_uuid?: string;
  src_inst_uuid?: string;
  dst_inst_uuid?: string;
}

export function isSelfAssociation(srcModelId?: string, dstModelId?: string): boolean {
  return Boolean(srcModelId) && srcModelId === dstModelId;
}

export function resolveAssociationEndpoints(input: AssociationEndpointInput): AssociationEndpoints {
  const currentUuid = String(input.currentUuid || '');
  const peerUuid = String(input.peerUuid || '');
  if (isSelfAssociation(input.srcModelId, input.dstModelId)) {
    return {
      srcInstUuid: currentUuid,
      dstInstUuid: peerUuid,
    };
  }
  return {
    srcInstUuid: input.srcModelId === input.currentModelId ? currentUuid : peerUuid,
    dstInstUuid: input.dstModelId === input.currentModelId ? currentUuid : peerUuid,
  };
}

export function resolveAssociationRecordEndpoints(
  record: AssociationPeerRecord,
  group: { src_model_id?: unknown; dst_model_id?: unknown },
  currentModelId: string,
  currentUuid: string,
): AssociationEndpoints {
  const srcInstUuid = String(record.src_inst_uuid || '');
  const dstInstUuid = String(record.dst_inst_uuid || '');
  if (srcInstUuid && dstInstUuid) {
    return { srcInstUuid, dstInstUuid };
  }
  return resolveAssociationEndpoints({
    srcModelId: group.src_model_id ? String(group.src_model_id) : undefined,
    dstModelId: group.dst_model_id ? String(group.dst_model_id) : undefined,
    currentModelId,
    currentUuid,
    peerUuid: String(record.inst_uuid || ''),
  });
}

export function excludeCurrentInstanceFromPicker<T extends { inst_uuid?: string }>(
  rows: T[],
  currentUuid: string,
  srcModelId?: string,
  dstModelId?: string,
): T[] {
  if (!isSelfAssociation(srcModelId, dstModelId) || !currentUuid) {
    return rows;
  }
  return rows.filter((row) => String(row.inst_uuid || '') !== currentUuid);
}
