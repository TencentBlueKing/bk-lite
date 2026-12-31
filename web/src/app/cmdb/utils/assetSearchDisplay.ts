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
  { color: '#1f5fbf', borderColor: 'transparent', background: '#eef3fb' },
  { color: '#0f7aaf', borderColor: 'transparent', background: '#eef6fb' },
  { color: '#0c7d6a', borderColor: 'transparent', background: '#eef8f5' },
  { color: '#1a864c', borderColor: 'transparent', background: '#eef8f2' },
  { color: '#5b45c4', borderColor: 'transparent', background: '#f4f1fb' },
  { color: '#8a3fbe', borderColor: 'transparent', background: '#f7f1fb' },
  { color: '#b03d72', borderColor: 'transparent', background: '#fbf2f6' },
  { color: '#b03d4c', borderColor: 'transparent', background: '#fbf3f4' },
  { color: '#b05e18', borderColor: 'transparent', background: '#fbf6ef' },
  { color: '#8f6a12', borderColor: 'transparent', background: '#fbf7ee' },
  { color: '#3f52c4', borderColor: 'transparent', background: '#f2f4fb' },
  { color: '#2464b0', borderColor: 'transparent', background: '#eef4fb' },
  { color: '#0d7a94', borderColor: 'transparent', background: '#eef7f9' },
  { color: '#5d6a18', borderColor: 'transparent', background: '#f6f8ee' },
  { color: '#a83a8c', borderColor: 'transparent', background: '#fbf2f8' },
  { color: '#7a4cbc', borderColor: 'transparent', background: '#f5f2fb' },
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
