import { ListItem } from '@/types';
import { UnitMap } from '@/app/monitor/types/event';

const COMPARISON_METHOD: ListItem[] = [
  { label: '>', value: '>' },
  { label: '<', value: '<' },
  { label: '=', value: '=' },
  { label: '≠', value: '!=' },
  { label: '≥', value: '>=' },
  { label: '≤', value: '<=' }
];

// 枚举类型指标的操作符（只有 = 和 ≠）
const ENUM_COMPARISON_METHOD: ListItem[] = [
  { label: '=', value: '=' },
  { label: '≠', value: '!=' }
];

const SCHEDULE_UNIT_MAP: UnitMap = {
  secMin: 10,
  secMax: 59,
  minMin: 1,
  minMax: 59,
  hourMin: 1,
  hourMax: 23,
  dayMin: 1,
  dayMax: 1
};

export { COMPARISON_METHOD, ENUM_COMPARISON_METHOD, SCHEDULE_UNIT_MAP };
