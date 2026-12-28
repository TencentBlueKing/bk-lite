import type { K8sDaemonSetToleration } from '@/components/k8s-tolerations/tolerations';
import { MetricItem } from '@/app/monitor/types';
import React from 'react';

export interface OrderParam {
  id: number;
  sort_order: number;
  [key: string]: any;
}

export interface IntegrationMonitoredObject {
  key?: string;
  node_ids?: string | string[] | null;
  instance_name?: string | null;
  group_ids?: string[];
  url?: string | null;
  urls?: string | string[] | null;
  ip?: string | null;
  instance_id?: string;
  instance_type?: string;
  endpoint?: string | null;
  server?: string | null;
  host?: string | null;
  port?: string | null;
  jmx_url?: string | null;
  ENV_PORT?: string | null;
  ENV_HOST?: string | null;
  [key: string]: any;
}

export interface NodeConfigParam {
  configs?: any;
  collect_type?: string;
  monitor_object_id?: number;
  instances?: Omit<IntegrationMonitoredObject, 'key'>[];
}

export interface MetricInfo {
  type?: string;
  name?: string;
  display_name?: string;
  metric_group?: number;
  monitor_object?: number;
  instance_id_keys?: string[];
  id?: number;
  query?: string;
  data_type?: string;
  unit?: string;
  description?: string;
  display_description?: string;
  dimensions?: string[];
  is_ifmib?: boolean;
}

export interface FilterItem {
  name: string | null;
  method: string | null;
  value: string;
}

export interface GroupingRules {
  type?: string;
  metric_id?: number;
  filter?: FilterItem[];
}

export interface RuleInfo {
  type?: string;
  name?: string;
  rule?: GroupingRules;
  organizations?: string[];
  monitor_object?: number;
  metric?: number;
  id?: number;
}

export interface InstanceInfo {
  organizations?: (string | number)[];
  organization?: (string | number)[];
  instance_name?: string;
  instance_id?: string;
  name?: string;
  keys?: React.Key[];
}

export interface ObjectInstItem {
  instance_id: string;
  agent_id: string;
  organizations: string[];
  time: string;
  [key: string]: unknown;
}

export interface MetricListItem {
  id: string;
  name: string;
  monitor_plugin?: React.Key;
  child: MetricItem[];
  display_name?: string;
  isOpen?: boolean;
  is_pre: boolean;
  /** 当前分组内的指标是否全部由公共 IF-MIB 表提供。 */
  is_ifmib_group?: boolean;
}

export interface DimensionItem {
  name: string;
  description?: string;
  [key: string]: unknown;
}

export interface EnumItem {
  name: string | null;
  id: number | null;
  [key: string]: unknown;
}

export interface IntegrationAccessProps {
  showInterval?: boolean;
}

export interface InstNameConfig {
  index: number;
  field: string;
  dataIndex?: string;
}

export interface PluginItem {
  name: string;
  display_name?: string;
  plugin_id?: number;
  template_id?: string;
  template_type?: string;
  is_custom?: boolean;
  display_description?: string;
  collector: string;
  collect_type: string;
  status: string;
  collect_mode: string;
  configured?: boolean;
  config_source?: 'configured' | 'reported_only' | 'configured_reported';
  pack_version?: string;
  applied_pack_version?: string;
  latest_pack_version?: string;
  time: string;
  config_ids?: string[];
  need_update?: boolean;
  hand_edited?: boolean;
  can_update?: boolean;
}

export interface TemplateAccessGuideMetricItem {
  name: string;
  display_name?: string;
  description?: string;
  unit?: string;
  data_type?: string;
  dimensions?: any[];
}

export interface TemplateAccessGuideInstanceIdDimensionItem {
  key: string;
  required: boolean;
  description: string;
}

export interface TemplateAccessGuideDoc {
  template_id: string;
  display_name: string;
  plugin_id: number;
  description: string;
  metrics: TemplateAccessGuideMetricItem[];
  organization_id: number;
  cloud_region_id: number;
  monitor_object_id: number;
  instance_type: string;
  monitor_object_name: string;
  instance_id_keys: string[];
  endpoint: string;
  line_protocol_example: string;
  line_protocol_example_without_timestamp: string;
  line_protocol_example_with_timestamp_ms: string;
}

export interface PluginGuideDoc {
  has_guide: boolean;
  content: string;
  locale: string;
  source: string | null;
  name?: string;
}

export type CollectorPackStatusCode =
  | 'ready'
  | 'missing'
  | 'unknown'
  | 'not_applicable'
  | '';

export interface CollectorPackStatus {
  applicable: boolean;
  status: CollectorPackStatusCode;
  collector: string;
  imported_package_version?: string;
}

export interface FlowAccessGuideDoc {
  protocol: FlowProtocol;
  endpoint: string;
  endpoint_protocol?: string;
  listener_endpoints?: {
    protocol: string;
    protocol_name: string;
    endpoint: string;
    port: number;
  }[];
  has_multiple_listener_endpoints?: boolean;
  sampling_rule: string;
}

export type FlowProtocol = 'netflow' | 'sflow';

export interface FlowGuideParams {
  protocol: FlowProtocol;
  cloud_region_id: number;
  monitor_object_id: number;
}

export interface FlowDetectParams {
  instance_id: string;
  protocol: FlowProtocol;
  monitor_object_id: number;
}

export interface FlowAssetPayload {
  protocol: FlowProtocol;
  monitor_object_id: number;
  cloud_region_id: number;
  ip: string;
  name: string;
  fallback_sampling_rate: number;
  organizations: React.Key[];
  instance_id?: string;
}

export interface FlowIntegrationApi {
  createFlowAsset: (data: FlowAssetPayload) => Promise<any>;
  updateFlowAsset: (
    data: Partial<FlowAssetPayload> & { instance_id: string }
  ) => Promise<any>;
  getFlowGuide: (params: FlowGuideParams) => Promise<FlowAccessGuideDoc>;
  detectFlowStatus: (data: FlowDetectParams) => Promise<any>;
  [key: string]: unknown;
}

export interface SnmpCollectTemplateDoc {
  plugin_id: number;
  template_id?: string;
  display_name: string;
  content: string;
  type: string;
  config_type: string;
  file_type: string;
  retry_config_ids?: Array<string | number>;
}

export interface ConfigItem {
  id: number;
  collect_type: string;
  config_type?: string;
  agent_id: string;
  status: string;
  time: number;
  config_content?: any;
  config_id: string;
  config_ids?: string[];
}

export interface ShowModalParams {
  instanceName: string;
  instanceId: number;
  selectedConfigId?: string;
  monitorObjId?: React.Key;
  objName: string;
  plugins?: PluginItem[];
  showTemplateList?: boolean;
  allowUnbind?: boolean;
}

export interface TemplateDrawerRef {
  showModal: (params: ShowModalParams) => void;
  syncPlugins: (instanceId: number | string, plugins: PluginItem[]) => void;
}

export interface K8sCommandData {
  command?: string;
  monitor_object_id?: number;
  instance_id?: string;
  cloud_region_id?: number;
  interval?: number;
  image_registry_prefix?: string;
  tolerations?: K8sDaemonSetToleration[] | null;
}

export type K3sSignalStatus = 'success' | 'pending' | 'error';

export interface K3sVerificationSignal {
  status: K3sSignalStatus;
  metric: string;
}

export interface K3sVerificationResult {
  status: 'success' | 'partial' | 'pending' | 'error';
  signals: {
    cluster: K3sVerificationSignal;
    container: K3sVerificationSignal;
    node: K3sVerificationSignal;
  };
}

export interface K3sCommandData {
  install_command: string;
  uninstall_command: string;
  expires_in: number;
  monitor_object_id: number;
  instance_id: string;
  cloud_region_id: number;
}

export interface AccessConfigProps {
  onNext: (data?: any) => void;
  commandData?: K8sCommandData;
}

export interface CollectorInstallProps {
  onNext: () => void;
  onPrev: () => void;
  commandData?: K8sCommandData;
}

export interface AccessCompleteProps {
  onReset: () => void;
}
