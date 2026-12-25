import { MODEL_ICON_BY_ID } from '@/components/model-icons/modelIds';

export const BUILD_IN_MODEL = Array.from(MODEL_ICON_BY_ID, ([key, icon]) => ({ key, icon }));

// 值类型
export const ATTR_TYPE_LIST = [
  {
    id: 'str',
    name: 'string',
  },
  {
    id: 'int',
    name: 'number',
  },
  {
    id: 'enum',
    name: 'enumeration',
  },
  {
    id: 'tag',
    name: 'tag',
  },
  {
    id: 'time',
    name: 'time',
  },
  {
    id: 'user',
    name: 'user',
  },
  {
    id: 'pwd',
    name: 'password',
  },
  {
    id: 'bool',
    name: 'boolean',
  },
  {
    id: 'organization',
    name: 'organization',
  },
  {
    id: 'table',
    name: 'table',
  },
  {
    id: 'attachment',
    name: 'attachment',
  },
  {
    id: 'image',
    name: 'image',
  },
];

export const CONSTRAINT_List = [
  {
    id: 'n:n',
    name: 'N-N',
  },
  {
    id: 'n:1',
    name: 'N-1',
  },
  {
    id: '1:n',
    name: '1-N',
  },
  {
    id: '1:1',
    name: '1-1',
  },
];
