export const IMMEDIATE_STAGE_IDS = ['dispatch', 'collect', 'upload', 'sync', 'finished'] as const;

export type ImmediateStageId = (typeof IMMEDIATE_STAGE_IDS)[number];
export type ImmediateStepVisual = 'done' | 'current' | 'pending' | 'failed';

export interface ImmediateRunLog {
  time: string;
  stage: string;
  result: string;
  error_code: string;
  target?: string;
  channel?: string;
}

export interface ImmediateRun {
  id: string;
  stage: string;
  round_key: string;
  operator: string;
  started_at: string;
  finished_at: string;
  error_stage: string;
  error_code: string;
  logs: ImmediateRunLog[];
}

export interface ImmediateIpDiscoveryInstances {
  subnet_uuids?: unknown;
  scan_method?: unknown;
  ports?: unknown;
}

export interface ImmediateTaskView {
  name?: string;
  model_id?: string;
  task_type?: string;
  driver_type?: string;
  ip_range?: string | null;
  params?: Record<string, unknown> | null;
  instances?: Array<Record<string, unknown>> | ImmediateIpDiscoveryInstances | null;
  credential?: Array<Record<string, unknown>> | Record<string, unknown> | null;
  access_point?: Array<{ id?: string; name?: string }> | null;
}

const ERROR_TEXT: Record<string, string> = {
  node_busy: '节点正在执行另一次采集',
  dispatch_failed: '指令没有下发到节点',
  channel_upload_failed: '这一通道的数据没有上报成功',
  stage_timeout: '超过时限，没有收到完成回程',
  sync_failed: '写入 CMDB 失败',
  marker_not_paired: '完成标记没有配上这一轮',
  marker_not_published: '采集已结束，但完成标记没有写入',
  acceptance_missing: '采集器没有返回接纳结果',
  periodic_in_progress: '周期任务正在采集，本次手动执行已终止。',
  missing_round_key: '采集器没有带回这一轮的身份',
  not_linux: '采集节点不是 Linux',
  config_missing: '采集配置还没有下发到节点',
  node_mismatch: '执行节点不匹配',
  withdraw_failed: '暂停配置没有撤回，周期采集可能继续',
  config_version_changed: '节点配置已变化，这一轮没有写入',
  collect_failed: '目标资源没有采集成功',
  collection_failed: '目标资源没有采集成功',
  snmp_no_response: '设备没有 SNMP 响应',
  snmp_authorization_failed: '认证失败',
  snmp_capability_denied: '权限不足',
  protocol_probe_no_response: '无响应',
  authentication_failed: '认证失败',
  credential_user: '用户名不正确',
  credential_password: '密码不正确',
  credential_user_or_password: '用户名或密码不正确',
  credential_database: '数据库名不正确',
  credential_token: '令牌不正确',
  target_unreachable: '目标不可达',
  tls_validation_failed: '证书校验没有通过',
  plugin_timeout: '采集超时',
  empty_raw: '这一轮没有读到可写入的数据',
  all_raw_failed: '这一轮采集结果全部失败',
  partial: '有一部分数据没有写入',
  credential_ok: '凭据可用',
  probe_ok: '探测通过',
  network_unreachable: '网络不通',
  credential_rejected: '凭据不正确',
  permission_denied: '权限不足',
  no_response: '无响应',
  protocol_or_tls: '协议或证书不符',
  service_unavailable: '服务不可用',
  rate_limited: '请求被限流',
  unsupported: '不能测',
  probe_error: '探测异常',
  system_error: '系统错误',
  no_credential: '凭据未配置',
  tcp_connection_refused: '连接被拒绝',
  tcp_connect_timeout: '连接超时',
  tcp_connect_failed: '连接失败',
  tcp_no_route: '没有路由',
  dns_resolution_failed: '解析失败',
  domain_missing: '域名缺失',
  tls_handshake_failed: '握手失败',
  service_credential_rejected: '服务凭据不正确',
  enable_rejected: 'Enable 未通过',
  local_channel_ok: '本机执行通道可用',
  capability_denied: '权限不足',
  protocol_mismatch: '对端不是预期协议',
  redfish_protocol_mismatch: '对端不是预期协议',
  influxdb_protocol_mismatch: '对端不是预期协议',
};

const GENERIC_FAILURE = new Set([
  '指令下发失败',
  '资源采集失败',
  '通道上报失败',
  '落库失败',
  '这一段超时',
  '数据上报失败',
  '采集结果没有返回',
]);

const STACK_TEXT = /Traceback|File ["'][^"']+["'], line \d+|\b[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)\b/;

const TARGET_KEYS = ['ip', 'host', 'hostname', 'address', 'url', 'inst_name', 'instance_name'];

function stageIndex(stage: string) {
  const index = IMMEDIATE_STAGE_IDS.indexOf(stage as ImmediateStageId);
  return index < 0 ? 0 : index;
}

function textValue(value: unknown): string {
  if (typeof value === 'string') return value.trim();
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return '';
}

export function unwrapImmediateRun(body: unknown): ImmediateRun | null {
  if (!body || typeof body !== 'object') return null;
  const record = body as Record<string, unknown>;
  const payload = record.result === true && 'data' in record ? record.data : body;
  if (!payload || typeof payload !== 'object') return null;
  const run = payload as Partial<ImmediateRun>;
  if (!run.id || !run.stage) return null;
  return {
    id: String(run.id),
    stage: String(run.stage),
    round_key: String(run.round_key || ''),
    operator: String(run.operator || ''),
    started_at: String(run.started_at || ''),
    finished_at: String(run.finished_at || ''),
    error_stage: String(run.error_stage || ''),
    error_code: String(run.error_code || ''),
    logs: Array.isArray(run.logs) ? run.logs : [],
  };
}

export function progressSteps(run: ImmediateRun | null) {
  if (!run) {
    return IMMEDIATE_STAGE_IDS.map((id) => ({ id, visual: 'pending' as const }));
  }
  if (run.stage === 'failed' && run.error_code === 'periodic_in_progress') {
    return IMMEDIATE_STAGE_IDS.map((id, index) => ({
      id,
      visual: (index === 0 ? 'done' : 'pending') as ImmediateStepVisual,
    }));
  }
  if (run.stage === 'failed') {
    const failedAt = stageIndex(run.error_stage || 'dispatch');
    return IMMEDIATE_STAGE_IDS.map((id, index) => ({
      id,
      visual: (index < failedAt ? 'done' : index === failedAt ? 'failed' : 'pending') as ImmediateStepVisual,
    }));
  }
  const current = stageIndex(run.stage);
  const finished = run.stage === 'finished';
  return IMMEDIATE_STAGE_IDS.map((id, index) => ({
    id,
    visual: (finished || index < current ? 'done' : index === current ? 'current' : 'pending') as ImmediateStepVisual,
  }));
}

export function progressNoteKey(run: ImmediateRun | null, taskType: string) {
  if (!run) return 'empty';
  if (run.error_code === 'periodic_in_progress') return 'periodic';
  if (run.stage === 'failed') return 'failed';
  const configFile = taskType === 'config_file' || taskType === 'network_config_file';
  if (configFile && (run.stage === 'upload' || run.stage === 'finished')) return 'configUpload';
  if (run.stage === 'upload') return 'uploadReady';
  if (run.stage === 'dispatch') return 'dispatch';
  if (run.stage === 'sync') return 'sync';
  if (run.stage === 'finished') return 'finished';
  return 'collect';
}

export const EXECUTION_RECORD_IDS = ['dispatch', 'collect', 'upload', 'sync'] as const;

export function executionRecords(run: ImmediateRun | null) {
  const visuals = new Map(progressSteps(run).map((step) => [step.id, step.visual]));
  return EXECUTION_RECORD_IDS.map((id) => {
    const visual = visuals.get(id) || 'pending';
    const latest = [...(run?.logs || [])].reverse().find((log) => log.stage === id);
    return {
      id,
      visual,
      time: latest?.time || '',
      errorCode: String(latest?.error_code || ''),
      detail: visual === 'pending' ? '' : String(latest?.result || ''),
    };
  });
}

export function progressStatus(run: ImmediateRun | null) {
  if (!run) return 'empty';
  if (run.stage === 'failed') return 'failed';
  if (run.stage === 'finished') return 'done';
  return 'running';
}

export function errorCodeText(code: string) {
  if (!code || STACK_TEXT.test(code)) return '';
  return ERROR_TEXT[code] || '未能判定具体原因';
}

export function visibleFailureDetail(result: string, reason: string) {
  const text = result.trim();
  if (STACK_TEXT.test(text)) return reason || '这一步失败';
  if (!text) return reason;
  if (reason && GENERIC_FAILURE.has(text)) return reason;
  if (reason && /^成功 \d+ 条，失败 \d+ 条$/.test(text)) return `${text}。${reason}`;
  return text;
}

export function uploadChannels(run: ImmediateRun | null) {
  const seen = new Map<string, { channel: string; result: string; errorCode: string }>();
  for (const log of run?.logs || []) {
    const channel = String(log.channel || '').trim();
    if (!channel) continue;
    seen.set(channel, {
      channel,
      result: String(log.result || ''),
      errorCode: String(log.error_code || ''),
    });
  }
  return [...seen.values()];
}

export function isKubernetesTask(task: ImmediateTaskView | null) {
  return task?.model_id === 'k8s' || task?.model_id === 'k8s_cluster' || task?.task_type === 'k8s';
}

function firstCredential(task: ImmediateTaskView | null) {
  const raw = task?.credential;
  if (Array.isArray(raw)) return raw[0] && typeof raw[0] === 'object' ? raw[0] : null;
  return raw && typeof raw === 'object' ? raw : null;
}

function credentialText(task: ImmediateTaskView | null, key: 'port' | 'host' | 'ip') {
  const item = firstCredential(task);
  return item ? textValue(item[key]) : '';
}

export function collectTargetLabel(task: ImmediateTaskView | null) {
  const params = task?.params || {};
  const range = textValue(task?.ip_range) || textValue(params.ip_range);
  if (range) return range;
  const instances = task?.instances;
  const instance = Array.isArray(instances)
    ? instances.find((item) => item && typeof item === 'object') || null
    : null;
  if (!Array.isArray(instances) && instances && typeof instances === 'object') {
    const subnetUuids = instances.subnet_uuids;
    if (Array.isArray(subnetUuids) && subnetUuids.length > 0) {
      return `${subnetUuids.length} 个子网`;
    }
  }
  const host =
    TARGET_KEYS.map((key) => textValue(params[key])).find(Boolean) ||
    textValue(instance?.ip_addr) ||
    textValue(instance?.ip) ||
    credentialText(task, 'host') ||
    credentialText(task, 'ip');
  const port = textValue(params.port) || credentialText(task, 'port');
  if (host && port) return `${host}:${port}`;
  if (host) return host;
  return textValue(instance?.inst_name) || textValue(instance?.name) || '—';
}

export function collectNodeLabel(task: ImmediateTaskView | null) {
  const point = task?.access_point?.[0];
  return textValue(point?.name) || textValue(point?.id) || '—';
}
