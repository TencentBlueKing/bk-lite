import type { DateRangeValue } from '@/app/ops-analysis/types/dateRange';

export type ChartType =
  | 'line'
  | 'bar'
  | 'pie'
  | 'single'
  | 'multiValue'
  | 'table'
  | 'eventTable'
  | 'eventTimeline'
  | 'cardList'
  | 'topN'
  | 'gauge'
  | 'radar'
  | 'nodeGraph'
  | 'topologyMap'
  | 'room3D'
  | 'message';

export type DataSourceSourceType =
  | 'nats'
  | 'mysql'
  | 'postgresql'
  | 'rest_api'
  | 'excel'
  | 'prometheus'
  | 'elasticsearch';

/** 接口返回字段定义（数据源级配置） */
export interface ResponseFieldDefinition {
  key: string;
  title: string;
  value_type: 'string' | 'number' | 'boolean' | 'datetime';
  description?: string;
}

/** 接口字段定义配置（数据源级别） */

/** 表格列配置（组件级别的列配置） */
export interface TableColumnConfig {
  key: string;
  title: string;
  visible: boolean;
  order: number;
  width?: number;
}

/** 表格默认配置（数据源级别的默认列配置） */
export interface TableDefaultConfig {
  columns: TableColumnConfig[];
}

export interface DatasourceItem {
  id: number;
  created_at: string;
  updated_at: string;
  created_by: string;
  updated_by: string;
  domain: string;
  updated_by_domain: string;
  name: string;
  source_type?: DataSourceSourceType;
  /** 普通列表接口返回；分享元数据刻意不返回，避免暴露内部执行路径 */
  rest_api?: string;
  build_in_key?: string | null;
  portable_key?: string | null;
  connection_config?: Record<string, any>;
  connection_overrides?: Record<string, any>;
  connection?: number | null;
  connection_id?: number | null;
  query_config?: Record<string, any>;
  transform_config?: {
    enabled?: boolean;
    query?: string;
    /** 仅用于识别已保存的 Python 残留，保存成功后不再写回。 */
    script?: string;
    language?: string;
  };
  excel_materialization?: {
    status?: string;
    generation?: number;
    success_slot_id?: number | null;
    candidate_slot_id?: number | null;
    candidate_status?: string | null;
    error_code?: string;
    error_summary?: string;
    success_updated_at?: string | null;
    has_saved_source?: boolean;
    can_retry?: boolean;
  };
  desc: string;
  // [内部预留] is_active 字段仅后端/导入导出链路使用，前端不再暴露
  params: ParamItem[];
  chart_type: ChartType[];
  namespaces: number[];
  namespace_options?: Array<{
    id: number;
    name: string;
  }>;
  tag?: number[];
  groups?: number[];
  hasAuth?: boolean;
  /** 模块许可名，与 hasAppAccess / get_client 的 app 名对齐；空则不按模块隐藏 */
  required_app?: string | null;
  field_schema?: ResponseFieldDefinition[];
  is_build_in?: boolean;
  permissions?: string[];
}

export interface DataSourcePreviewResult {
  items: Record<string, any>[];
  count: number;
  fields: ResponseFieldDefinition[];
  warnings?: string[];
  raw_items?: Record<string, any>[];
  raw_count?: number;
  raw_fields?: ResponseFieldDefinition[];
  transform_error?: { code?: string; message?: string } | null;
  filter_error?: { code?: string; message?: string } | null;
}

export interface OperateModalProps {
  open: boolean;
  mode: 'add' | 'edit' | 'view';
  currentRow?: DatasourceItem;
  onClose: () => void;
  onSuccess?: () => void;
}

export type DataSourceParamFilterType =
  | 'filter'
  | 'fixed'
  | 'params';
export type ConditionLogic = 'AND' | 'OR';

export interface ConditionFilterItem {
  field?: string;
  op?: string;
  value?: unknown;
}

export interface ConditionFilterValue {
  logic?: ConditionLogic;
  items?: ConditionFilterItem[];
}

export type ConditionFieldValueType = 'string' | 'number' | 'enum' | 'tag';

export interface ConditionFieldOption {
  value: string;
  label: string;
  valueType?: ConditionFieldValueType;
  options?: Array<{ label: string; value: string | number }>;
}

export interface ConditionFieldSource {
  kind: 'static' | 'dynamic';
  items?: ConditionFieldOption[];
  sourceId?: number;
  /** 内置源的稳定键。主键已删除后，只能用它找回重新种入的同一内置源。 */
  builtinKey?: string;
  /** 保存当时的名称和地址，只用于展示，不参与查找。 */
  sourceSnapshot?: { name?: string; restApi?: string };
  sourceRef?: SourceRef;
  valueField?: string;
  labelField?: string;
  queryParams?: Record<string, OptionsQueryParamValue>;
}

export interface InputOption {
  label: string;
  value: string | number;
  /** 合并指标时被代表编号收拢的旧编号。回显时旧值对上后改写成代表编号。 */
  legacyIds?: Array<string | number>;
}

export interface RestApiSourceRef {
  type: 'rest_api';
  value: string;
}

export type SourceRef = RestApiSourceRef;

export interface StaticOptionsSource {
  type: 'static';
  staticItems: InputOption[];
}

/** 选项查询入参：整值字面量，或整值引用其它参数。禁止与字面量拼接。 */
export type OptionsQueryParamValue =
  | string
  | number
  | boolean
  | null
  | { ref: string };

export interface DynamicOptionsSource {
  type: 'dynamic';
  sourceId?: number;
  /** 内置源的稳定键。主键已删除后，只能用它找回重新种入的同一内置源。 */
  builtinKey?: string;
  /** 保存当时的名称和地址，只用于展示，不参与查找。 */
  sourceSnapshot?: { name?: string; restApi?: string };
  sourceRef?: SourceRef;
  valueField: string;
  labelField: string;
  /** 选项查询请求参数。值为字面量或 { ref }；YAML 整值 $name$ / $name:type$ 读入时归一成 { ref }。 */
  queryParams?: Record<string, OptionsQueryParamValue>;
  /** 上游为空时的提示文案 key。 */
  emptyUpstreamHintKey?: string;
}

export type InputControlConfig =
  | {
    control: 'input';
  }
  | {
    control: 'organization';
  }
  | {
    control: 'select' | 'radio';
    optionsSource: StaticOptionsSource | DynamicOptionsSource;
    componentSwitch?: boolean;
    multiple?: boolean;
    maxCount?: number;
    /** select 专用：dropdown 为默认下拉；table 点击后弹表格批量勾选 */
    picker?: 'dropdown' | 'table';
  }
  | {
    control: 'conditionFilter';
    fields: ConditionFieldSource;
  }
  | {
    /** 这个参数的提交值是某个数据变量的取值列，不再渲染输入控件。 */
    control: 'dataVariable';
    dataVariableId: string;
  };

/** Prometheus 查询参数的多语句形态。单条且无图例时仍存字符串。 */
export type PromqlQueryRows = Array<{ legend?: string; query: string }>;

export interface ParamItem {
  id?: string;
  name: string;
  value: string | number | boolean | Array<string | number> | PromqlQueryRows | [number, number] | DateRangeValue | ConditionFilterValue | { dataVariableId: string } | null | undefined;
  alias_name: string;
  type?: string;
  filterType?: DataSourceParamFilterType;
  desc?: string;
  required?: boolean;
  /**
   * 旧字段：手动下拉选项，只读兼容历史数据；
   * 新配置写入 inputConfig。
   */
  options?: Array<{ label: string; value: string | number }>;
  /**
   * 新字段：参数输入控件配置（文本输入 / 静态选项 / 动态数据源 / 组织树）。
   */
  /** 组件主动设置的筛选控件，可用于创建全局项。旧组件的数据源快照没有此标志。 */
  filterInputCustomized?: boolean;
  inputConfig?: InputControlConfig;
  /**
   * 兼容只读：旧组织筛旁路字段。读取时归一为 inputConfig.control=organization。
   */
  inputMode?: string;
}
