import React from 'react';

export interface ControllerCardProps {
  id: string;
  name: string;
  system?: string[];
  introduction: string;
  icon: string;
}

export interface LogStep {
  action: string;
  status: InstallerTaskStatus;
  message: string;
  timestamp: string;
  details?: InstallerStepDetails;
}

export type InstallerTaskStatus =
  | 'success'
  | 'error'
  | 'timeout'
  | 'running'
  | 'waiting'
  | 'installing'
  | 'installed'
  | (string & {});

export type InstallerStepCode =
  | 'fetch_session'
  | 'clock_check'
  | 'prepare_dirs'
  | 'prepare_directories'
  | 'download'
  | 'download_package'
  | 'stop_service'
  | 'extract'
  | 'extract_package'
  | 'write_config'
  | 'configure_runtime'
  | 'install'
  | 'run_package_installer'
  | 'install_complete'
  | 'complete'
  | (string & {});

export type InstallerStepLabelMap = Partial<
  Record<InstallerStepCode, string>
>;

export interface InstallerProgressMetric {
  percent?: number;
  current?: number;
  total?: number;
  unit?: string;
}

export interface InstallerFailureContext {
  bucket?: string;
  file_key?: string;
  package_name?: string;
  cpu_architecture?: string;
  install_dir?: string;
  target_path?: string;
  exit_code?: number;
  node_time?: string;
  server_time?: string;
  clock_offset_seconds?: number;
  clock_skew_seconds?: number;
  max_clock_skew_seconds?: number;
}

export interface InstallerFailure {
  message?: string;
  type?: string;
  code?: number;
  summary?: string;
  context?: InstallerFailureContext;
  retriable?: boolean;
  raw_error?: string;
}

export interface InstallerStepDetails {
  installer_event?: boolean;
  raw_step?: InstallerStepCode;
  step_index?: number;
  step_total?: number;
  progress?: InstallerProgressMetric;
  timestamp?: string;
  error?: string;
  installer_message?: string;
  failure?: InstallerFailure;
  node_time?: string;
  server_time?: string;
  clock_offset_seconds?: number;
  clock_skew_seconds?: number;
  max_clock_skew_seconds?: number;
}

export interface InstallerProgressSummary {
  current_step?: InstallerStepCode;
  current_status?: InstallerTaskStatus;
  current_message?: string;
  progress?: InstallerProgressMetric;
  step_index?: number;
  step_total?: number;
}

export interface InstallerEventSummary {
  state?: string;
  expected_steps?: InstallerStepCode[];
  expected_count?: number;
  observed_count?: number;
  completed_steps?: InstallerStepCode[];
  completed_count?: number;
  missing_steps?: InstallerStepCode[];
  duplicate_count?: number;
  last_step?: InstallerStepCode | null;
  last_status?: InstallerTaskStatus | null;
  anomalies?: string[];
  steps?: LogStep[];
}

export type ControllerInstallDisplayState =
  | 'waiting'
  | 'credential_failed'
  | 'command_running'
  | 'command_failed'
  | 'installer_waiting'
  | 'installer_no_report'
  | 'installer_running'
  | 'installer_finalizing'
  | 'installer_failed'
  | 'connectivity_waiting'
  | 'connectivity_failed'
  | 'success'
  | 'success_without_detail'
  | 'success_with_incomplete_detail'
  | (string & {});

export type ControllerInstallDisplayPhase =
  | 'credential_validation'
  | 'command_dispatch'
  | 'installer_execution'
  | 'node_connectivity'
  | (string & {});

export type ControllerInstallDisplaySeverity =
  | 'default'
  | 'processing'
  | 'warning'
  | 'error'
  | 'success'
  | (string & {});

export interface ControllerInstallDisplay {
  state: ControllerInstallDisplayState;
  phase: ControllerInstallDisplayPhase;
  severity: ControllerInstallDisplaySeverity;
  installer_steps_received?: boolean;
}

export interface OperationTaskResult {
  overall_status?: InstallerTaskStatus;
  connectivity_observed?: boolean;
  connectivity_observed_node_id?: string;
  connectivity_observed_at?: string;
  steps?: LogStep[];
  installer_progress?: InstallerProgressSummary;
  installer_summary?: InstallerEventSummary;
  controller_install_display?: ControllerInstallDisplay;
  failure?: InstallerFailure;
}

export interface ControllerInstallProgressRow {
  id?: string | number;
  ip?: string;
  node_name?: string;
  node_id?: string | number;
  task_node_id?: string | number;
  os?: string;
  cpu_architecture?: string;
  organizations?: string[];
  port?: number;
  username?: string;
  winrm_scheme?: 'http' | 'https';
  winrm_transport?: 'ntlm';
  winrm_cert_validation?: boolean;
  status?: InstallerTaskStatus | null;
  result?: OperationTaskResult | null;
}

export interface ControllerManualInstallStatusItem {
  node_id: React.Key;
  status: InstallerTaskStatus | null;
  result: OperationTaskResult | null;
}

export interface StatusConfig {
  text: string;
  tagColor: 'success' | 'error' | 'processing' | 'warning';
  borderColor: string;
  stepStatus: 'finish';
  icon: React.ReactNode;
}

export interface RetryInstallParams {
  task_id?: React.Key;
  task_node_ids?: React.Key[];
  password?: string;
  port?: string | number;
  username?: string;
  private_key?: string;
  winrm_scheme?: 'http' | 'https';
  winrm_transport?: 'ntlm';
  winrm_cert_validation?: boolean;
}

export interface InstallingProps {
  onNext: () => void;
  cancel: () => void;
  installData: any;
}

export interface NodeItem {
  ip: string;
  node_name: string;
  organizations: React.Key[];
  node_id: string;
  cpu_architecture?: string;
}
export interface ManualInstallController {
  cloud_region_id?: React.Key;
  os?: string;
  cpu_architecture?: string;
  package_id?: React.Key;
  nodes?: NodeItem[];
  push_targets?: Array<'cmdb' | 'monitor'>;
}

export interface BulkInstallAttempt {
  ip: string;
  node_name: string;
  cpu_architecture: string;
  status: string;
  message: string;
  online: boolean;
  attempt_count: number;
}

export interface BulkInstallDownload {
  filename: string;
  url: string;
}

export interface BulkInstallBatch {
  batch_id: number;
  status: string;
  max_success_count: number;
  accepted_count: number;
  failure_count: number;
  expires_at: string;
  command: string;
  download?: BulkInstallDownload | null;
  items: BulkInstallAttempt[];
}

export interface BulkInstallCopyResult {
  command: string;
  download?: BulkInstallDownload | null;
}

export interface InstallPageListParams {
  cloud_region_id: number;
  page?: number;
  page_size?: number;
  ip?: string;
  type?: string;
  os?: string;
  package_version?: string;
  cpu_architecture?: string;
  status?: string;
  created_from?: string;
  created_to?: string;
  expires_from?: string;
  expires_to?: string;
}

export interface InstallPagePayload<T> {
  count: number;
  page: number;
  page_size: number;
  items: T[];
}

export interface InstallPageRemoteTask {
  id: number;
  created_at: string;
  created_by: string;
  type: string;
  os: string;
  package_version: string;
  success_count: number;
  failure_count: number;
  running_count: number;
}

export interface InstallPageRemoteNode {
  task_node_id: number;
  ip: string;
  node_name: string;
  node_id: string;
  os: string;
  status: string;
  username: string;
  port: number;
  winrm_scheme?: 'http' | 'https';
  winrm_transport?: 'ntlm';
  winrm_cert_validation?: boolean;
  result?: Record<string, unknown> | null;
}

export interface InstallPageManualRecord {
  id: number;
  created_at: string;
  created_by: string;
  os: string;
  cpu_architecture: string;
  package_version: string;
  package_version_id: number;
  host_count: number;
  waiting_count: number;
  installed_count: number;
  incomplete_count: number;
}

export interface InstallPageManualHost {
  id: number;
  ip: string;
  node_name: string;
  node_id: string;
  status: string;
}

export interface InstallPageBulkBatch {
  id: number;
  created_at: string;
  created_by: string;
  os: string;
  package_version: string;
  package_version_id: number;
  accepted_count: number;
  max_success_count: number;
  expires_at: string;
  status: string;
}

export interface InstallPageBulkAttempt {
  id: number;
  ip: string;
  node_name: string;
  cpu_architecture: string;
  status: string;
  message: string;
}

export interface InstallPageAdjustParams {
  cloud_region_id: number;
  expires_in_days: number;
  max_success_count: number;
  package_id: number;
}

export interface CreateBulkInstallParams {
  cloud_region_id: number;
  package_id: number;
  max_success_count: number;
  expires_in_days: number;
  push_targets?: string[];
}

export interface OperationGuidanceProps {
  ip: string;
  nodeName: string;
  installerSession?: string;
  os?: string;
  cpu_architecture?: string;
  installerVersion?: string;
  defaultInstallerVersion?: string;
  nodeData?: any;
}

export interface InstallerArtifactMetadata {
  os: string;
  cpu_architecture?: string;
  architecture?: string;
  filename: string;
  version: string;
  object_key: string;
  alias_object_key: string;
  download_url: string;
}

export interface InstallerManifest {
  default_version: string;
  artifacts: Record<string, Record<string, InstallerArtifactMetadata>>;
}
