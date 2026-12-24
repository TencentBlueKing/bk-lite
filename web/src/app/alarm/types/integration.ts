import type { EventCoreFields } from './alarms';
import type { AlertSourceIntegrationGuide as BaseIntegrationGuide } from './integration-guide';

export type {
  K8sDownloadFile,
  K8sMeta,
  K8sRenderParams,
  IntegrationGuideStepItem,
  IntegrationGuideSetupStep,
  IntegrationGuideParameterMappingItem,
  IntegrationGuideVerificationCheck,
  IntegrationGuideVerification,
  IntegrationGuideFieldMappingItem,
  IntegrationGuideTroubleshootingItem,
} from './integration-guide';

interface Config {
  url?: string;
  params?: Record<string, unknown>;
  method?: string;
  headers?: Record<string, unknown>;
  timeout?: number;
  content_type?: string;
  examples?: Record<string, string>;
  event_fields_mapping?: Record<string, string>;
  event_fields_desc_mapping?: Record<string, string>;
}

export interface K8sCloudRegion {
  id: number;
  name: string;
}

export interface SnmpTrapNodeItem {
  id?: number | string;
  name?: string;
  ip?: string;
  [key: string]: any;
}

export interface SnmpTrapNodeListResponse {
  nodes?: SnmpTrapNodeItem[];
}

export interface CloudFieldLanding {
  name: string;
  source: string;
  target: string;
}

export interface CloudFieldMappingRow {
  field: string;
  from: string;
  detail: string;
}

export interface CloudGuideSection {
  title: string;
  paragraphs: string[];
}

export interface CloudGuideExample {
  title: string;
  explain: string;
  lands: string[];
  curl: string;
}

export interface CloudGuideBaseInfo {
  id: string;
  url: string;
  method: string;
  headers?: Record<string, string>;
  params?: Record<string, string>;
  content_type?: string;
  description?: string;
}

export interface AlertSourceIntegrationGuide extends BaseIntegrationGuide {
  webhook_url_with_secret?: string;
  examples?: { CURL?: string; Python?: string };
  field_landing?: CloudFieldLanding[];
  field_mapping?: CloudFieldMappingRow[];
  field_mapping_note?: string;
  sections?: CloudGuideSection[];
  example_items?: CloudGuideExample[];
  base_info?: CloudGuideBaseInfo;
  catalog_text?: string;
  report_fields?: Array<{
    event: string;
    title: string;
    level: string;
    resource: string;
    stateless?: boolean;
  }>;
}

export interface SourceItem {
  id: number;
  event_count: number | null | undefined | string;
  last_event_time: string;
  created_at: string;
  updated_at: string;
  created_by: string;
  updated_by: string;
  name: string;
  source_id: string;
  source_type: string;
  config?: Config;
  logo: string | null;
  access_type: string;
  is_active: boolean;
  is_effective: boolean;
  description: string;
}

export interface AlertSourceOption {
  id: number;
  name: string;
  source_id: string;
  source_type: string;
}

export interface RawEventData {
    item: string;
    level: string;
    title: string;
    value: number;
    labels: Record<string, string>;
    status: string;
    end_time: string;
    start_time: string;
    annotations: Record<string, string>;
    description: string;
    external_id: string;
    resource_id: number;
    resource_name: string;
    resource_type: string;
}

export interface EventTableItem extends EventCoreFields {
    push_source_id?: string;
    raw_data: RawEventData;
    assignee: string[];
}

export interface TeamSecretItem {
    team_id: string;
    team_name?: string;
    has_secret: boolean;
}

export type TeamSecretsResponse = TeamSecretItem[] | { team_secrets: TeamSecretItem[] };

export interface TeamSecretResponse {
    team_id: string;
    secret: string;
}
