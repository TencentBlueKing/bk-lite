export type ChangeOperationTone =
  | 'create'
  | 'update'
  | 'delete'
  | 'execute'
  | 'relation'
  | 'unknown';

export interface StableTypeStyle {
  color: string;
  borderColor: string;
  background: string;
}

const TYPE_STYLE_PALETTE: StableTypeStyle[] = [
  { color: '#3d6cb5', borderColor: 'transparent', background: '#eef3fb' },
  { color: '#3a7ea3', borderColor: 'transparent', background: '#eef6fb' },
  { color: '#3d8a78', borderColor: 'transparent', background: '#eef8f5' },
  { color: '#3d8a5c', borderColor: 'transparent', background: '#eef8f2' },
  { color: '#6d5bb8', borderColor: 'transparent', background: '#f4f1fb' },
  { color: '#8a56b0', borderColor: 'transparent', background: '#f7f1fb' },
  { color: '#b45b82', borderColor: 'transparent', background: '#fbf2f6' },
  { color: '#b85c68', borderColor: 'transparent', background: '#fbf3f4' },
  { color: '#b57a3d', borderColor: 'transparent', background: '#fbf6ef' },
  { color: '#9a7a2e', borderColor: 'transparent', background: '#fbf7ee' },
  { color: '#5a68b0', borderColor: 'transparent', background: '#f2f4fb' },
  { color: '#3f74ad', borderColor: 'transparent', background: '#eef4fb' },
  { color: '#3a8496', borderColor: 'transparent', background: '#eef7f9' },
  { color: '#6d7a3a', borderColor: 'transparent', background: '#f6f8ee' },
  { color: '#a85a90', borderColor: 'transparent', background: '#fbf2f8' },
  { color: '#7d63b0', borderColor: 'transparent', background: '#f5f2fb' },
];

export const getChangeOperationTone = (
  type?: string
): { labelKey: string; tone: ChangeOperationTone } => {
  switch (type) {
    case 'create_entity':
      return { labelKey: 'AssetSearch.operationTypes.create', tone: 'create' };
    case 'update_entity':
      return { labelKey: 'AssetSearch.operationTypes.update', tone: 'update' };
    case 'delete_entity':
      return { labelKey: 'AssetSearch.operationTypes.delete', tone: 'delete' };
    case 'execute':
      return { labelKey: 'AssetSearch.operationTypes.execute', tone: 'execute' };
    case 'create_edge':
      return { labelKey: 'AssetSearch.operationTypes.createRelation', tone: 'relation' };
    case 'delete_edge':
      return { labelKey: 'AssetSearch.operationTypes.deleteRelation', tone: 'relation' };
    default:
      return { labelKey: 'AssetSearch.operationTypes.unknown', tone: 'unknown' };
  }
};

const getStableTypeHash = (value: string) => {
  let hash = 0;
  Array.from(value).forEach((char) => {
    hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  });
  return hash;
};

export const getStableTypeStyle = (value?: string): StableTypeStyle => {
  if (!value) {
    return TYPE_STYLE_PALETTE[1];
  }
  return TYPE_STYLE_PALETTE[getStableTypeHash(value) % TYPE_STYLE_PALETTE.length];
};
