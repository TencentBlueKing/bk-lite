export const APP_TAGS = [
  'routine_ops',
  'monitor_alarm',
  'automation',
  'security_audit',
  'performance_analysis',
  'ops_plan',
] as const;

export type AppTagKey = typeof APP_TAGS[number];

// 早期版本 Web 端移动节点把「运维规划」写成 ops_planning，读取时归一到 ops_plan
export const APP_TAG_ALIASES: Record<string, AppTagKey> = {
  ops_planning: 'ops_plan',
};

export interface AppTagColor {
  bg: string;
  text: string;
}

export const APP_TAG_LABEL_KEYS = {
  routine_ops: 'workbench.routineOps',
  monitor_alarm: 'workbench.monitorAlarm',
  automation: 'workbench.automation',
  security_audit: 'workbench.securityAudit',
  performance_analysis: 'workbench.performanceAnalysis',
  ops_plan: 'workbench.opsPlan',
} satisfies Record<AppTagKey, string>;

export const APP_TAG_COLORS = {
  routine_ops: { bg: '#EDF4FF', text: '#155AEF' },
  monitor_alarm: { bg: '#F4F5F8', text: '#F43B2C' },
  automation: { bg: '#F4F5F8', text: '#FF9C07' },
  security_audit: { bg: '#F4F5F8', text: '#27C274' },
  performance_analysis: { bg: '#F4F5F8', text: '#475468' },
  ops_plan: { bg: '#e1edfc', text: '#155AEF' },
} satisfies Record<AppTagKey, AppTagColor>;

const DEFAULT_APP_TAG_COLOR: AppTagColor = {
  bg: '#F4F5F8',
  text: '#475468',
};

const APP_TAG_CLASS_KEYS = {
  routine_ops: 'tagRoutine',
  monitor_alarm: 'tagMonitor',
  automation: 'tagAutomation',
  security_audit: 'tagSecurity',
  performance_analysis: 'tagPerformance',
  ops_plan: 'tagOps',
} satisfies Record<AppTagKey, string>;

const resolveAppTagKey = (tag: string): AppTagKey | null => {
  const key = APP_TAG_ALIASES[tag] ?? tag;
  return APP_TAGS.includes(key as AppTagKey) ? (key as AppTagKey) : null;
};

export const getAppTagColor = (tag: string): AppTagColor => {
  const key = resolveAppTagKey(tag);
  return key ? APP_TAG_COLORS[key] : DEFAULT_APP_TAG_COLOR;
};

export const getAppTagClassKey = (tag: string): string => {
  const key = resolveAppTagKey(tag);
  return key ? APP_TAG_CLASS_KEYS[key] : 'tag';
};

export const getAppTagLabel = (tag: string, translate: (id: string) => string): string => {
  const key = resolveAppTagKey(tag);
  return key ? translate(APP_TAG_LABEL_KEYS[key]) : tag;
};
