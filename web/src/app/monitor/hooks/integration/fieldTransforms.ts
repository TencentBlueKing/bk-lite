// 同一份插件配置有回填、编辑提交和自动接入三条路径，字段顺序影响最终请求。
interface Transform {
  mapping?: Record<string, unknown>;
  type?: string;
  split?: string | boolean;
  join?: string | boolean;
  array_join?: string | boolean;
  regex?: string;
  nonempty_values?: unknown;
  empty_values?: unknown;
  prefix?: string;
  suffix?: string;
  flag?: string;
}

function mappingKey(key: string) {
  if (key === 'true') return true;
  if (key === 'false') return false;
  const number = Number(key);
  return Number.isNaN(number) ? key : number;
}

function splitList(value: unknown, delimiter: string | boolean) {
  if (value == null) return [];
  if (typeof value !== 'string') return value;
  const separator = typeof delimiter === 'string' ? delimiter : ',';
  return value.split(separator).map((item) => item.trim()).filter(Boolean);
}

function keyValueList(value: unknown) {
  if (Array.isArray(value)) {
    return value.map((item) => {
      if (typeof item !== 'string') return item;
      const index = item.indexOf('=');
      return index < 0
        ? { key: item, value: '' }
        : { key: item.slice(0, index), value: item.slice(index + 1) };
    });
  }
  if (!value || typeof value !== 'object') return [];
  return Object.entries(value).map(([key, item]) => ({ key, value: String(item ?? '') }));
}

export function toFormValue(value: unknown, rule?: Transform) {
  if (!rule) return value;
  if (rule.mapping) {
    for (const [key, source] of Object.entries(rule.mapping)) {
      const values = Array.isArray(source) ? source : [source];
      if (values.some((item) => item === value)) {
        value = mappingKey(key);
        break;
      }
    }
  }
  if (rule.regex && typeof value === 'string') {
    const match = value.match(new RegExp(rule.regex));
    if (match) value = match[1] || match[0];
  }
  if (rule.split) value = splitList(value, rule.split);
  if (rule.nonempty_values) {
    const text = value == null ? '' : String(value).trim();
    value = text ? rule.nonempty_values : (rule.empty_values || []);
  }
  if (rule.array_join) {
    const separator = typeof rule.array_join === 'string' ? rule.array_join : ',';
    if (Array.isArray(value)) value = value.join(separator);
    else if (value == null) value = '';
  }

  switch (rule.type) {
    case 'number': return Number(value);
    case 'string': return String(value);
    case 'parseInt': return parseInt(value as string, 10);
    case 'parseFloat': return parseFloat(value as string);
    case 'boolean': return Boolean(value);
    case 'json_string': return value && typeof value === 'object' ? JSON.stringify(value, null, 2) : '';
    case 'key_value_list': return keyValueList(value);
    default: return value;
  }
}

function entries(value: unknown): [string, string][] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item) => String(item?.key || '').trim())
    .map((item) => [String(item.key).trim(), String(item.value ?? '')]);
}

function submitValue(value: unknown, rule: Transform, mode: 'create' | 'edit') {
  if (rule.mapping && (mode === 'edit' || value !== undefined)) {
    for (const [key, target] of Object.entries(rule.mapping)) {
      if (value === mappingKey(key)) {
        value = target;
        break;
      }
    }
  }
  if (mode === 'create' && value === undefined) return value;

  switch (rule.type) {
    case 'number': return Number(value);
    case 'string': return String(value);
    case 'key_value_env_array': return entries(value).map(([key, item]) => `${key}=${item}`);
    default: return value;
  }
}

// 自动接入在附加单位前拆分，不处理编辑专用的 JSON、模板和数组拼接。
export function toCreateValue(value: unknown, rule?: Transform) {
  if (!rule) return value;
  value = submitValue(value, rule, 'create');
  if (rule.split && typeof value === 'string') value = splitList(value, rule.split);
  if (rule.suffix && value != null) value = String(value) + rule.suffix;
  return withOptionalFlag(value, rule.flag);
}

export function toEditValue(value: unknown, rule: Transform) {
  value = submitValue(value, rule, 'edit');
  if (rule.type === 'key_value_map') value = Object.fromEntries(entries(value));
  if (rule.type === 'json_parse') {
    value = value ? JSON.parse(String(value)) : {};
    if (
      value && typeof value === 'object' && !Array.isArray(value) &&
      Object.prototype.hasOwnProperty.call(value, 'X-BK-Auth-Type')
    ) {
      throw new Error('自定义请求头不能包含保留字段 X-BK-Auth-Type');
    }
  }
  if (rule.prefix && value != null) value = rule.prefix + String(value);
  if (rule.suffix && value != null) value = String(value) + rule.suffix;
  if (rule.join) {
    const separator = typeof rule.join === 'string' ? rule.join : ',';
    if (Array.isArray(value)) {
      value = value.map((item) => String(item).trim()).filter(Boolean).join(separator);
    } else if (value == null) value = '';
  }
  return rule.split ? splitList(value, rule.split) : value;
}

// 0 是有效值，空白参数不下发给采集进程。
export function withOptionalFlag(value: unknown, flag?: string) {
  if (!flag) return value;
  const text = value == null ? '' : String(value).trim();
  return text ? `${flag} ${text}` : '';
}
