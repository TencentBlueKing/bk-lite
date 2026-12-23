import { TopologyNodeData } from './topology';
import type {
  ParamItem,
  DatasourceItem,
  InputControlConfig,
} from './dataSource';
import type { ValueMapping } from '@/app/ops-analysis/utils/valueMapping';
import type {
  CardListConfig,
  CardListLeadingConfig,
} from '@/app/ops-analysis/utils/cardList';

export type { CardListConfig, CardListLeadingConfig };
import type { ThresholdColorConfig } from '@/app/ops-analysis/utils/thresholdUtils';
import type { Dayjs } from 'dayjs';
import type { OpsChartThemeMode } from '@/app/ops-analysis/utils/chartTheme';
import type {
  ApplicationTopologyConfig,
  NetworkStatusTopologyConfig,
  RelatedTopologyConfig,
  Room3DConfig,
  SceneWidgetType,
} from './sceneWidget';
import type { Application3DWallConfig } from '@/app/ops-analysis/utils/application3DWallConfig';
import type { OpsAnalysisWidgetSurface } from '@/app/ops-analysis/utils/chartTypeSurface';
import type { DataVariable } from '@/app/ops-analysis/utils/dataVariable';
import type { DateRangeValue } from './dateRange';
import type { SingleValueStyleConfig } from '@/app/ops-analysis/utils/singleValueStyle';

export type FilterType = 'selector' | 'fixed';

export interface EChartsInstance {
  dispatchAction: (action: {
    type: string;
    name?: string;
    [key: string]: unknown;
  }) => void;
  setOption: (option: unknown) => void;
  resize: () => void;
  dispose: () => void;
  [key: string]: unknown;
}

export interface TimeConfig {
  selectValue: number;
  rangePickerVaule: [Dayjs, Dayjs] | null;
}

export interface OtherConfig {
  timeSelector?: TimeConfig;
  /** 画布级数据变量。引用处只存 id，名称只用于回显。 */
  dataVariables?: DataVariable[];
  /**
   * 仪表盘横向格数。缺省或 12 表示按旧 12 列保存的 x/w；
   * 当前运行时为 24，打开旧盘时换算一次后写入 24。
   */
  gridCols?: number;
  /** 仪表盘行高（px）。缺省为旧版 60，当前为 30；换算后的布局保存时写入。 */
  gridRowHeight?: number;
  [key: string]: unknown;
}

export interface TimeRangeData {
  start: number;
  end: number;
  selectValue: number;
  rangePickerVaule: [Dayjs, Dayjs] | null;
}

export interface LayoutChangeItem {
  i: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface AddComponentConfig {
  name?: string;
  description?: string;
  defaultWidth?: number;
  defaultHeight?: number;
  dataSource?: string | number;
  chartType?: string;
  sceneWidgetType?: SceneWidgetType;
  networkStatusTopology?: NetworkStatusTopologyConfig;
  relatedTopology?: RelatedTopologyConfig;
  applicationTopology?: ApplicationTopologyConfig;
  room3D?: Room3DConfig;
  application3DWall?: Application3DWallConfig;
  dataSourceParams?: ParamItem[];
  tableConfig?: TableConfig;
}

/** 表格筛选字段配置（组件级别） */
export interface TableFilterFieldConfig {
  key: string;
  label: string;
  inputType: 'keyword' | 'time_range';
}

/** 表格列配置（组件级别） */
export interface TableColumnConfigItem {
  key: string;
  title: string;
  visible: boolean;
  order: number;
  width?: number;
  columnType?: 'data' | 'actions';
  /** 单元格展示形态；缺省为 text */
  cellType?: 'text' | 'colorBackground';
  /** 列级值映射（枚举/范围等 → 文案/颜色） */
  valueMappings?: ValueMapping[];
  /** 列级数值阈值配色 */
  cellThresholdColors?: ThresholdColorConfig[];
  /** 只在仪表盘方案里表示删除该列。应用后不会留在画布上。 */
  removed?: boolean;
}

/** 表格组件配置 */
export interface TableConfig {
  filterFields?: TableFilterFieldConfig[];
  columns?: TableColumnConfigItem[];
}

export interface NodeGraphFieldConfig {
  nodeGraphIdentityMode?: 'ip' | 'service';
  nodeGraphSourceField?: string;
  nodeGraphTargetField?: string;
  nodeGraphValueField?: string;
  nodeGraphTargetPortField?: string;
}

export interface NumericUnitFieldConfig {
  unit?: string;
  /** 结构化单位 id（bytesIEC/bps/ms/percent/short…）。设置后启用单位库自动量纲；
   *  未设置时回退到自由文本 unit（向后兼容）。 */
  unitId?: string;
  conversionFactor?: number;
  decimalPlaces?: number;
}

export interface TopNFieldConfig {
  topNLabelField?: string;
  topNValueField?: string;
  /** 缺省 relative：条宽按当前列表最大值。absolute：按 barMax，没有则用 gaugeMax。 */
  barMode?: 'relative' | 'absolute';
  /** absolute 模式下的满分。条宽为 clamp(value, 0, barMax) / barMax。 */
  barMax?: number;
}

export interface ValueConfig extends NodeGraphFieldConfig, NumericUnitFieldConfig, TopNFieldConfig {
  chartType?: string;
  /** 折线柱状合成图的两路来源。普通图表没有这个字段。 */
  sources?: unknown[];
  sceneWidgetType?: SceneWidgetType;
  networkStatusTopology?: NetworkStatusTopologyConfig;
  relatedTopology?: RelatedTopologyConfig;
  applicationTopology?: ApplicationTopologyConfig;
  room3D?: Room3DConfig;
  application3DWall?: Application3DWallConfig;
  chartThemeMode?: OpsChartThemeMode;
  dataSource?: string | number;
  compare?: boolean;
  compareMode?: 'percent' | 'value';
  params?: Record<string, string | number | boolean | [number, number] | null>;
  dataSourceParams?: ParamItem[];
  tableConfig?: TableConfig;
  filterBindings?: FilterBindings;
  selectedFields?: string[];
  /** 单值可选说明字段；未设置时不渲染说明行 */
  descriptionField?: string;
  /** 从单个对象的多个数值字段拆成多行，并保持配置顺序。未配置时仍按数组排名。 */
  topNScalarFields?: Array<{ field: string; label?: string }>;
  /** 排行、饼图、柱状图的展示条数。缺省为全部。 */
  displayLimit?: number;
  /** 饼图和柱状图按数值降序。只存 true，缺省为关闭。 */
  sortByValue?: boolean;
  /** 柱状图堆叠。只存 true，缺省为并排。 */
  stackBars?: true;
  /** 柱状图和折线图的水平参考线。name 是线上画出的文字。color 缺省时用主题告警色。 */
  referenceLines?: Array<{ name: string; value: number; color?: string }>;
  /** 大屏已取行自动滚动。只存 true。 */
  autoScroll?: true;
  /** 自动滚动时一行用掉的秒数。缺省 2。 */
  scrollSeconds?: number;
  dimensionField?: string;
  valueField?: string;
  /** 折线/柱状多选数值。有值时优先于 valueField；只选一个时与 valueField 同时写入。 */
  valueFields?: string[];
  /** 折线/柱状按该字段取值拆系列。与两个及以上数值字段不能同时使用。 */
  seriesField?: string;
  /**
   * 与主图共用分类轴的另一组数值列，画成另一种形状。
   * 可以和主图数值重复。空数组与缺省相同。
   */
  overlayFields?: string[];
  /** 叠加按该字段取值拆成同一种形状。缺席表示不拆系列。不能等于分类字段。 */
  overlaySeriesField?: string;
  /** 叠加系列使用右侧纵轴。只存 true，缺省为与主系列共用左轴。 */
  overlayRightAxis?: true;
  /** 右轴打开后，叠加系列自己的单位。右轴关闭时忽略。 */
  overlayUnit?: string;
  overlayUnitId?: string;
  overlayConversionFactor?: number;
  overlayDecimalPlaces?: number;
  /** 从标量对象取两个及以上字段合成饼图；已有数组饼图不受影响。 */
  pieScalarFields?: Array<{ field: string; label?: string }>;
  multiValueLabelField?: string;
  multiValueValueField?: string;
  /** 值映射规则（值→文本/色），命中时覆盖数值展示与颜色。 */
  valueMappings?: ValueMapping[];
  thresholdColors?: ThresholdColorConfig[];
  /** 未设置时仍读取第一条选定字段。计数不使用 field。最新值使用 timeField。 */
  scalarCalc?: import('@/app/ops-analysis/utils/scalarReduction').ScalarCalcConfig;
  gaugeMin?: number;
  gaugeMax?: number;
  gaugeShape?: 'semicircle' | 'circle';
  eventTimeline?: {
    sortOrder?: 'asc' | 'desc';
    timeField?: string;
    titleField?: string;
    descriptionField?: string;
    categoryField?: string;
    statusField?: string;
    linkField?: string;
  };
  radar?: {
    min?: number;
    max?: number;
    indicators?: Array<{
      key: string;
      label?: string;
    }>;
    arrayNameField?: string;
    arrayValueField?: string;
  };
  cardList?: CardListConfig;
  /** 旧表格操作列。读取时迁成 interaction，保存不再写回。 */
  actions?: DashboardActionConfig[];
  interaction?: WidgetInteractionLink;
  appearance?: ScreenWidgetAppearance;
  /** 单值样式。缺省字段保持旧外观，不需要迁移。 */
  singleStyle?: SingleValueStyleConfig;
}

export type ScreenWidgetFrame = 'panel' | 'bare';

/** 设计画布外层 transform，或全屏/分享铺满后的视口像素。缺省是设计画布。 */
export type ScreenLayoutMode = 'designTransform' | 'viewportPixels';

export interface ScreenWidgetAppearance {
  frame?: ScreenWidgetFrame;
}

export interface ScreenRenderContext {
  enabled: boolean;
  fitScale: number;
  /**
   * 大屏相对设计尺寸的横向、纵向比例。铺满时两者可以不同。
   * designTransform 下它们是外层 CSS scale；viewportPixels 下几何已经乘过这两轴，
   * 这里只保留比例，不再表示外层 transform。
   */
  scaleX?: number;
  scaleY?: number;
  screenDensity: number;
  screenUiScale: number;
  widgetDensity: number;
  widgetUiScale: number;
  /**
   * fill 视口像素布局：几何已是屏幕 px，补偿按「无外层 transform」计算。
   * 缺省视为 designTransform。
   */
  layoutMode?: ScreenLayoutMode;
}

/** 旧操作列参数映射。只在读取时转成 interaction，配置界面不再编辑。 */
export interface DashboardActionParamMapping {
  key: string;
  source: 'rowField' | 'fixed';
  sourceKey?: string;
  value?: string | number | boolean | null;
}

/** 旧操作列。读取时只保留第一条并迁成 interaction，保存时删除。 */
export interface DashboardActionConfig {
  columnKey: string;
  text: string;
  url?: string;
  openMode?: 'sameTab' | 'newTab';
  params?: DashboardActionParamMapping[];
}

/** 组件只保留一条交互链接：标题行最右侧 >，或点击数据。 */
export type WidgetInteractionKind = 'title' | 'data';

export type WidgetInteractionOpenMode = 'sameTab' | 'newTab';

export interface WidgetInteractionLink {
  kind: WidgetInteractionKind;
  name: string;
  url: string;
  openMode: WidgetInteractionOpenMode;
}

export interface WidgetConfig extends ValueConfig {
  name: string;
  description?: string;
  defaultWidth?: number;
  defaultHeight?: number;
  tableConfig?: TableConfig;
}

export interface LayoutItem {
  i: string;
  x: number;
  y: number;
  w: number;
  h: number;
  name: string;
  description?: string;
  valueConfig?: ValueConfig;
}

export interface DashboardWidgetLayoutItem extends LayoutItem {
  itemType?: 'widget' | 'sceneWidget';
  groupId?: string | null;
}

export interface DashboardGroupLayoutItem {
  i: string;
  itemType: 'group';
  x: number;
  y: number;
  w: number;
  h: number;
  name: string;
  description?: string;
}

export type DashboardLayoutItem = DashboardWidgetLayoutItem | DashboardGroupLayoutItem;

export type ViewConfigItem = LayoutItem | TopologyNodeData;

export interface ViewConfigProps {
  open: boolean;
  /** Dashboard keeps ViewConfig mounted and may pass undefined while closed. */
  item?: ViewConfigItem | null;
  /** 同步返回 false 表示调用方拒绝了这份配置，表单保持未应用状态。异步确认不参与这次拒绝。 */
  onConfirm?: (values: WidgetConfig) => void | false | Promise<void>;
  onClose?: () => void;
  builtinNamespaceId?: number;
  showChartThemeMode?: boolean;
  surface?: OpsAnalysisWidgetSurface;
  /** 拓扑不插入统一筛选变量，名称和描述保持普通输入框。 */
  filterTemplateTokens?: boolean;
  /** 拓扑和大屏数据表单不提供单值样式。仪表盘抽屉默认开启。 */
  showSingleValueStyle?: boolean;
  variant?: 'drawer' | 'panel';
  /** 大屏检查器切换数据/交互时复用同一份表单。 */
  configSection?: 'data' | 'interaction';
  /** 面板模式的页签在外部。校验失败时切到当前没显示、且仍有错误的分区。 */
  onConfigSectionChange?: (section: 'data' | 'interaction') => void;
  /** 数据 / 样式 / 交互页当前是否有校验或提交错误，供外部页签画红点。 */
  onSectionErrorsChange?: (errors: {
    data: boolean;
    singleStyle: boolean;
    interaction: boolean;
  }) => void;
  /** 大屏当前容器样式。样式页切换时单独传入，避免整表重开。 */
  screenFrame?: ScreenWidgetFrame;
  onDirtyChange?: (dirty: boolean) => void;
  /**
   * 样式页已经写在组件上的单值样式。只盖到预览配置。
   * 数据表单 includeSingleStyle 仍为 false，提交不会带上它。
   */
  previewSingleStyle?: SingleValueStyleConfig;
  /** 面板模式把预览传送到这个节点。抽屉模式忽略。 */
  previewHost?: HTMLElement | null;
  /** 有 EditChart 时组件参数显示修复文案。不授予保存权限。 */
  canRepairOptionSource?: boolean;
  /** 把当前查询拷成画布上的一条数据变量。不传则不显示入口。 */
  onCreateDataVariable?: (variable: DataVariable) => void;
}

export interface ComponentSelectorConfigItem extends DatasourceItem {
  chartType: string;
  dataSource?: string | number;
  defaultWidth: number;
  defaultHeight: number;
  sceneWidgetType?: SceneWidgetType;
}

export interface ComponentSelectorProps {
  visible: boolean;
  onCancel: () => void;
  onOpenConfig?: (item: ComponentSelectorConfigItem) => void;
  /** 只把选中的数据源交回去，不进入组件配置。没有图表类型的数据源也可以选。 */
  onPickSource?: (item: DatasourceItem) => void;
  surface?: OpsAnalysisWidgetSurface;
  /** 只选数据源，不提供场景组件。 */
  hideSceneWidgets?: boolean;
}

export interface BaseWidgetProps {
  config?: ValueConfig;
  refreshKey?: number;
  onDataChange?: (data: unknown) => void;
  onReady?: (hasData?: boolean) => void;
}

export interface WidgetMeta {
  id: string;
  name: string;
  description: string;
  icon: string;
  category: string;
  defaultConfig?: any;
}

export interface WidgetDefinition {
  meta: WidgetMeta;
  configComponent?: React.ComponentType<any>;
}

// ==================== 统一筛选相关类型 ====================

/** 时间范围值 */
export interface TimeRangeValue {
  /** 自定义区间才有。快捷项只留 selectValue，避免把点选时的起止写死。 */
  start?: string;
  end?: string;
  selectValue?: number; // 快捷选择的分钟数，0表示自定义时间
}

/** 筛选值类型 */
export type FilterValue =
  | string
  | number
  | Array<string | number>
  | TimeRangeValue
  | DateRangeValue
  | null;

/** 筛选选项（用于下拉选择） */
export interface FilterOption {
  label: string;
  value: string;
}

/** 统一筛选项定义 */
export interface UnifiedFilterDefinition {
  id: string;
  key: string; // 参数 key（如 "time_range", "env", "namespace"）
  name: string; // 显示名称（用户可编辑）
  type: 'timeRange' | 'dateRange' | 'string' | 'number'; // 参数类型，用于绑定匹配；列表传参由 inputConfig.multiple 表达
  defaultValue?: FilterValue; // 默认值
  order: number; // 显示顺序
  enabled: boolean; // 是否启用
  inputMode?: 'input' | 'select' | 'radio' | 'organization'; // 兼容只读；新保存走 inputConfig.control
  /**
   * 旧字段：手动下拉选项（仅 inputMode 为 select/radio 时有效）。
   * 读取时由 normalizeInputConfig 自动按 static 模式处理。
   */
  options?: FilterOption[];
  inputConfig?: InputControlConfig;
}

/** Dashboard.filters 运行时结构（hook 内部使用） */
export interface DashboardFiltersState {
  definitions: UnifiedFilterDefinition[]; // 统一筛选项定义列表
  values: Record<string, FilterValue>; // 当前筛选值 { [filterId]: value }
}

/** Dashboard.filters 存储结构（直接数组） */
export type DashboardFilters = UnifiedFilterDefinition[];

/** 组件级绑定配置 */
export interface FilterBindings {
  [filterId: string]: boolean; // filterId -> 是否绑定
}

/** 扫描结果结构（用于配置弹窗） */
export interface ScannedFilterParam {
  key: string;
  type: 'string' | 'timeRange' | 'dateRange' | 'number';
  componentCount: number;
  sampleAlias: string;
  sampleDefaultValue: FilterValue;
}

/** 绑定校验结果 */
export interface BindingValidationResult {
  filterId: string;
  isValid: boolean;
  reason?: 'filter_not_found' | 'param_not_found' | 'type_mismatch';
}
