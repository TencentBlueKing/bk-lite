import {
  ControllerInstallProgressRow,
  ControllerInstallDisplay,
  ControllerInstallDisplayPhase,
  ControllerInstallDisplaySeverity,
  ControllerInstallDisplayState,
  InstallerFailure,
  InstallerFailureContext,
  InstallerEventSummary,
  InstallerProgressMetric,
  InstallerProgressSummary,
  InstallerStepCode,
  InstallerStepLabelMap,
  LogStep,
  OperationTaskResult
} from '../types/controller';

type TranslationFunction = (key: string) => string;

type InstallerFailureType = NonNullable<InstallerFailure['type']>;

const VALID_INSTALLER_STATUSES = new Set([
  'success',
  'error',
  'timeout',
  'running',
  'waiting',
  'installing',
  'installed'
]);

const clampNumber = (value: number, min: number, max: number) => {
  return Math.min(max, Math.max(min, value));
};

const normalizeNumber = (value?: number) => {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
};

const OFFSET_SUFFIX = /(?:Z|[+-]\d{2}:?\d{2})$/i;

export const asControllerInstallInstant = (value: string) => {
  const trimmed = value.trim();
  if (!trimmed || OFFSET_SUFFIX.test(trimmed)) {
    return trimmed;
  }
  return `${trimmed}Z`;
};

const normalizeText = (value?: string | null) => {
  if (typeof value !== 'string') {
    return null;
  }

  const normalized = value.trim();
  return normalized || null;
};

const normalizeFailureContext = (context?: InstallerFailureContext | null) => {
  if (!context) {
    return undefined;
  }

  const normalizedContext: InstallerFailureContext = {};
  const bucket = normalizeText(context.bucket);
  const fileKey = normalizeText(context.file_key);
  const packageName = normalizeText(context.package_name);
  const cpuArchitecture = normalizeText(context.cpu_architecture);
  const installDir = normalizeText(context.install_dir);
  const targetPath = normalizeText(context.target_path);
  const exitCode = normalizeNumber(context.exit_code);
  const nodeTime = normalizeText(context.node_time);
  const serverTime = normalizeText(context.server_time);
  const clockOffsetSeconds = normalizeNumber(context.clock_offset_seconds);
  const clockSkewSeconds = normalizeNumber(context.clock_skew_seconds);
  const maxClockSkewSeconds = normalizeNumber(context.max_clock_skew_seconds);

  if (bucket) normalizedContext.bucket = bucket;
  if (fileKey) normalizedContext.file_key = fileKey;
  if (packageName) normalizedContext.package_name = packageName;
  if (cpuArchitecture) normalizedContext.cpu_architecture = cpuArchitecture;
  if (installDir) normalizedContext.install_dir = installDir;
  if (targetPath) normalizedContext.target_path = targetPath;
  if (exitCode !== null) normalizedContext.exit_code = Math.round(exitCode);
  if (nodeTime) normalizedContext.node_time = nodeTime;
  if (serverTime) normalizedContext.server_time = serverTime;
  if (clockOffsetSeconds !== null)
    normalizedContext.clock_offset_seconds = clockOffsetSeconds;
  if (clockSkewSeconds !== null)
    normalizedContext.clock_skew_seconds = Math.max(clockSkewSeconds, 0);
  if (maxClockSkewSeconds !== null)
    normalizedContext.max_clock_skew_seconds = Math.max(
      Math.round(maxClockSkewSeconds),
      0
    );

  return Object.keys(normalizedContext).length ? normalizedContext : undefined;
};

const normalizeFailure = (failure?: InstallerFailure | null) => {
  if (!failure) {
    return undefined;
  }

  const normalizedFailure: InstallerFailure = {};
  const message = normalizeText(failure.message);
  const type = normalizeText(failure.type);
  const summary = normalizeText(failure.summary);
  const rawError = normalizeText(failure.raw_error);
  const code = normalizeNumber(failure.code);
  const context = normalizeFailureContext(failure.context);

  if (message) normalizedFailure.message = message;
  if (type) normalizedFailure.type = type;
  if (summary) normalizedFailure.summary = summary;
  if (rawError) normalizedFailure.raw_error = rawError;
  if (code !== null) normalizedFailure.code = Math.round(code);
  if (typeof failure.retriable === 'boolean') normalizedFailure.retriable = failure.retriable;
  if (context) normalizedFailure.context = context;

  return Object.keys(normalizedFailure).length ? normalizedFailure : undefined;
};

const normalizeProgress = (progress?: InstallerProgressMetric) => {
  if (!progress) {
    return null;
  }

  const percent = normalizeNumber(progress.percent);
  const current = normalizeNumber(progress.current);
  const total = normalizeNumber(progress.total);
  const unit = normalizeText(progress.unit);
  const normalizedProgress: InstallerProgressMetric = {};

  if (percent !== null) {
    normalizedProgress.percent = clampNumber(Math.round(percent), 0, 100);
  }
  if (current !== null) {
    normalizedProgress.current = Math.max(current, 0);
  }
  if (total !== null) {
    normalizedProgress.total = Math.max(total, 0);
  }
  if (unit) {
    normalizedProgress.unit = unit;
  }

  return Object.keys(normalizedProgress).length ? normalizedProgress : null;
};

const normalizeStringList = (values?: string[] | null) => {
  if (!Array.isArray(values)) {
    return [];
  }

  return values
    .map((value) => normalizeText(value))
    .filter((value): value is string => Boolean(value));
};

const normalizeDisplayString = <T extends string>(
  value: string | null | undefined,
  fallback: T
): T | string => {
  return normalizeText(value) || fallback;
};

const normalizeControllerInstallDisplay = (
  display?: ControllerInstallDisplay | null
): ControllerInstallDisplay | undefined => {
  if (!display) {
    return undefined;
  }

  return {
    state: normalizeDisplayString(
      display.state,
      'waiting'
    ) as ControllerInstallDisplayState,
    phase: normalizeDisplayString(
      display.phase,
      'credential_validation'
    ) as ControllerInstallDisplayPhase,
    severity: normalizeDisplayString(
      display.severity,
      'default'
    ) as ControllerInstallDisplaySeverity,
    installer_steps_received:
      typeof display.installer_steps_received === 'boolean'
        ? display.installer_steps_received
        : undefined
  };
};

export const normalizeInstallerStatus = (status?: string | null) => {
  if (!status) {
    return 'waiting';
  }

  return VALID_INSTALLER_STATUSES.has(status) ? status : 'running';
};

export const normalizeInstallerLogs = (steps?: LogStep[] | null): LogStep[] => {
  if (!Array.isArray(steps)) {
    return [];
  }

  return steps.map((step, index) => ({
    action: normalizeText(step.action) || `Step ${index + 1}`,
    status: normalizeInstallerStatus(step.status),
    message:
      normalizeText(step.message) ||
      normalizeText(step.details?.installer_message) ||
      '--',
    timestamp: normalizeText(step.timestamp) || '',
    details: step.details
      ? {
        ...step.details,
        raw_step: step.details.raw_step,
        step_index:
          normalizeNumber(step.details.step_index) === null
            ? undefined
            : Math.max(Math.round(step.details.step_index as number), 0),
        step_total:
          normalizeNumber(step.details.step_total) === null
            ? undefined
            : Math.max(Math.round(step.details.step_total as number), 0),
        progress: normalizeProgress(step.details.progress) || undefined,
        error: normalizeText(step.details.error) || undefined,
        installer_message:
          normalizeText(step.details.installer_message) || undefined,
        timestamp: normalizeText(step.details.timestamp) || undefined,
        failure: normalizeFailure(step.details.failure)
      }
      : undefined
  }));
};

export const normalizeInstallerSummary = (
  summary?: InstallerEventSummary | null
): InstallerEventSummary | undefined => {
  if (!summary) {
    return undefined;
  }

  const normalizedSummary: InstallerEventSummary = {
    state: normalizeText(summary.state) || undefined,
    expected_steps: normalizeStringList(summary.expected_steps) as InstallerStepCode[],
    expected_count:
      normalizeNumber(summary.expected_count) === null
        ? undefined
        : Math.max(Math.round(summary.expected_count as number), 0),
    observed_count:
      normalizeNumber(summary.observed_count) === null
        ? undefined
        : Math.max(Math.round(summary.observed_count as number), 0),
    completed_steps: normalizeStringList(summary.completed_steps) as InstallerStepCode[],
    completed_count:
      normalizeNumber(summary.completed_count) === null
        ? undefined
        : Math.max(Math.round(summary.completed_count as number), 0),
    missing_steps: normalizeStringList(summary.missing_steps) as InstallerStepCode[],
    duplicate_count:
      normalizeNumber(summary.duplicate_count) === null
        ? undefined
        : Math.max(Math.round(summary.duplicate_count as number), 0),
    last_step: (normalizeText(summary.last_step || undefined) as InstallerStepCode) || null,
    last_status: normalizeText(summary.last_status || undefined)
      ? normalizeInstallerStatus(summary.last_status)
      : null,
    anomalies: normalizeStringList(summary.anomalies),
    steps: normalizeInstallerLogs(summary.steps)
  };

  return normalizedSummary;
};

export const normalizeInstallerResult = (
  result?: OperationTaskResult | null
): OperationTaskResult | null => {
  if (!result) {
    return null;
  }

  let installerProgress: InstallerProgressSummary | undefined;

  if (result.installer_progress) {
    installerProgress = {
      ...result.installer_progress,
      current_status: normalizeInstallerStatus(
        result.installer_progress.current_status
      ),
      current_message:
        normalizeText(result.installer_progress.current_message) || undefined,
      progress: normalizeProgress(result.installer_progress.progress) || undefined,
      step_index:
        normalizeNumber(result.installer_progress.step_index) === null
          ? undefined
          : Math.max(Math.round(result.installer_progress.step_index as number), 0),
      step_total:
        normalizeNumber(result.installer_progress.step_total) === null
          ? undefined
          : Math.max(Math.round(result.installer_progress.step_total as number), 0)
    };
  }

  return {
    overall_status: result.overall_status,
    connectivity_observed: result.connectivity_observed === true,
    connectivity_observed_node_id: normalizeText(
      result.connectivity_observed_node_id
    ) || undefined,
    connectivity_observed_at: normalizeText(result.connectivity_observed_at) || undefined,
    steps: normalizeInstallerLogs(result.steps),
    installer_progress: installerProgress,
    installer_summary: normalizeInstallerSummary(result.installer_summary),
    controller_install_display: normalizeControllerInstallDisplay(
      result.controller_install_display
    ),
    failure: normalizeFailure(result.failure)
  };
};

export const normalizeControllerInstallResult = normalizeInstallerResult;

export const normalizeControllerInstallRow = (
  row: ControllerInstallProgressRow
): ControllerInstallProgressRow => {
  return {
    ...row,
    status: normalizeInstallerStatus(row.status),
    result: normalizeInstallerResult(row.result)
  };
};

export const normalizeControllerInstallRows = (
  rows?: ControllerInstallProgressRow[] | null
): ControllerInstallProgressRow[] => {
  if (!Array.isArray(rows)) {
    return [];
  }

  return rows.map(normalizeControllerInstallRow);
};

export const INSTALLER_STEP_LABEL_KEYS: InstallerStepLabelMap = {
  credential_check: 'node-manager.cloudregion.node.stepCredentialCheck',
  run: 'node-manager.cloudregion.node.stepRunInstaller',
  connectivity_check: 'node-manager.cloudregion.node.stepWaitForNodeConnection',
  stop_run: 'node-manager.cloudregion.node.stepStopControllerService',
  delete_dir: 'node-manager.cloudregion.node.stepRemoveInstallationDirectory',
  delete_node: 'node-manager.cloudregion.node.stepRemoveNodeRecord',
  unzip: 'node-manager.cloudregion.node.stepExtractCollectorPackage',
  set_executable: 'node-manager.cloudregion.node.stepSetExecutablePermissions',
  prepare: 'node-manager.cloudregion.node.stepPreparePackage',
  dispatch_command: 'node-manager.cloudregion.node.stepSubmitCollectorAction',
  consume_ack: 'node-manager.cloudregion.node.stepWaitForSidecarAck',
  execute_command: 'node-manager.cloudregion.node.stepExecuteCollectorAction',
  callback_or_timeout: 'node-manager.cloudregion.node.stepAwaitCollectorResult',
  fetch_session: 'node-manager.cloudregion.node.installerStepFetchSession',
  clock_check: 'node-manager.cloudregion.node.installerStepClockCheck',
  prepare_dirs: 'node-manager.cloudregion.node.installerStepPrepareDirs',
  prepare_directories:
    'node-manager.cloudregion.node.installerStepPrepareDirs',
  download: 'node-manager.cloudregion.node.installerStepDownload',
  download_package: 'node-manager.cloudregion.node.installerStepDownload',
  stop_service: 'node-manager.cloudregion.node.installerStepStopService',
  extract: 'node-manager.cloudregion.node.installerStepExtract',
  extract_package: 'node-manager.cloudregion.node.installerStepExtract',
  write_config: 'node-manager.cloudregion.node.installerStepWriteConfig',
  configure_runtime:
    'node-manager.cloudregion.node.installerStepWriteConfig',
  install: 'node-manager.cloudregion.node.installerStepInstall',
  run_package_installer:
    'node-manager.cloudregion.node.installerStepInstall',
  install_complete: 'node-manager.cloudregion.node.installerStepComplete',
  complete: 'node-manager.cloudregion.node.installerStepComplete'
};

export const INSTALLER_STEP_SUGGESTION_KEYS: InstallerStepLabelMap = {
  fetch_session: 'node-manager.cloudregion.node.installerSuggestionFetchSession',
  clock_check: 'node-manager.cloudregion.node.installerSuggestionClockSkew',
  prepare_dirs: 'node-manager.cloudregion.node.installerSuggestionPrepareDirs',
  prepare_directories:
    'node-manager.cloudregion.node.installerSuggestionPrepareDirs',
  download: 'node-manager.cloudregion.node.installerSuggestionDownload',
  download_package: 'node-manager.cloudregion.node.installerSuggestionDownload',
  stop_service: 'node-manager.cloudregion.node.installerSuggestionStopService',
  extract: 'node-manager.cloudregion.node.installerSuggestionExtract',
  extract_package: 'node-manager.cloudregion.node.installerSuggestionExtract',
  write_config: 'node-manager.cloudregion.node.installerSuggestionWriteConfig',
  configure_runtime:
    'node-manager.cloudregion.node.installerSuggestionWriteConfig',
  install: 'node-manager.cloudregion.node.installerSuggestionInstall',
  run_package_installer:
    'node-manager.cloudregion.node.installerSuggestionInstall'
};

export const INSTALLER_FAILURE_REASON_KEYS: Partial<Record<InstallerFailureType, string>> = {
  object_missing: 'node-manager.cloudregion.node.installerFailureObjectMissing',
  bucket_missing: 'node-manager.cloudregion.node.installerFailureBucketMissing',
  connection: 'node-manager.cloudregion.node.installerFailureConnection',
  certificate: 'node-manager.cloudregion.node.installerFailureCertificate',
  winrm_busy: 'node-manager.cloudregion.node.installerFailureWinrmBusy',
  timeout: 'node-manager.cloudregion.node.installerFailureTimeout',
  auth: 'node-manager.cloudregion.node.installerFailureAuth',
  permission: 'node-manager.cloudregion.node.installerFailurePermission',
  file_busy: 'node-manager.cloudregion.node.installerFailureFileBusy',
  disk: 'node-manager.cloudregion.node.installerFailureDisk',
  package_invalid: 'node-manager.cloudregion.node.installerFailurePackageInvalid',
  arch_mismatch: 'node-manager.cloudregion.node.installerFailureArchMismatch',
  manual_recovery_required:
    'node-manager.cloudregion.node.installerFailureManualRecoveryRequired',
  clock_skew: 'node-manager.cloudregion.node.installerFailureClockSkew',
  unknown: 'node-manager.cloudregion.node.installerFailureUnknown'
};

export const INSTALLER_FAILURE_SUGGESTION_KEYS: Partial<Record<InstallerFailureType, string>> = {
  object_missing: 'node-manager.cloudregion.node.installerSuggestionObjectMissing',
  bucket_missing: 'node-manager.cloudregion.node.installerSuggestionBucketMissing',
  connection: 'node-manager.cloudregion.node.installerSuggestionConnection',
  certificate: 'node-manager.cloudregion.node.installerSuggestionCertificate',
  winrm_busy: 'node-manager.cloudregion.node.installerSuggestionWinrmBusy',
  timeout: 'node-manager.cloudregion.node.installerSuggestionTimeout',
  auth: 'node-manager.cloudregion.node.installerSuggestionAuth',
  permission: 'node-manager.cloudregion.node.installerSuggestionPermission',
  file_busy: 'node-manager.cloudregion.node.installerSuggestionFileBusy',
  disk: 'node-manager.cloudregion.node.installerSuggestionDisk',
  package_invalid: 'node-manager.cloudregion.node.installerSuggestionPackageInvalid',
  arch_mismatch: 'node-manager.cloudregion.node.installerSuggestionArchMismatch',
  clock_skew: 'node-manager.cloudregion.node.installerSuggestionClockSkew'
};

export const INSTALLER_FAILURE_CONTEXT_LABEL_KEYS: Partial<Record<keyof InstallerFailureContext, string>> = {
  bucket: 'node-manager.cloudregion.node.failureContextBucket',
  file_key: 'node-manager.cloudregion.node.failureContextFileKey',
  package_name: 'node-manager.cloudregion.node.failureContextPackageName',
  cpu_architecture: 'node-manager.cloudregion.node.failureContextArchitecture',
  install_dir: 'node-manager.cloudregion.node.failureContextInstallDir',
  target_path: 'node-manager.cloudregion.node.failureContextTargetPath',
  exit_code: 'node-manager.cloudregion.node.failureContextExitCode',
  node_time: 'node-manager.cloudregion.node.failureContextNodeTime',
  server_time: 'node-manager.cloudregion.node.failureContextServerTime',
  clock_offset_seconds:
    'node-manager.cloudregion.node.failureContextClockOffset',
  clock_skew_seconds: 'node-manager.cloudregion.node.failureContextClockSkew',
  max_clock_skew_seconds:
    'node-manager.cloudregion.node.failureContextMaxClockSkew'
};

export const formatInstallerProgressValue = (value?: number, unit?: string) => {
  const normalizedValue = normalizeNumber(value);

  if (normalizedValue === null) {
    return null;
  }

  if (unit === 'bytes') {
    if (normalizedValue === 0) {
      return '0 B';
    }

    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const base = Math.min(
      Math.floor(Math.log(normalizedValue) / Math.log(1024)),
      units.length - 1
    );
    const formatted = normalizedValue / 1024 ** base;
    return `${formatted >= 10 ? formatted.toFixed(0) : formatted.toFixed(1)} ${units[base]}`;
  }

  return `${normalizedValue}`;
};

export const getInstallerProgressPercent = (
  progress?: InstallerProgressMetric
) => {
  const normalizedProgress = normalizeProgress(progress);

  if (normalizedProgress?.percent !== null && normalizedProgress?.percent !== undefined) {
    return normalizedProgress.percent;
  }

  if (
    normalizedProgress?.current !== null &&
    normalizedProgress?.current !== undefined &&
    normalizedProgress?.total !== null &&
    normalizedProgress?.total !== undefined &&
    normalizedProgress.total > 0
  ) {
    return clampNumber(
      Math.round((normalizedProgress.current / normalizedProgress.total) * 100),
      0,
      100
    );
  }

  return null;
};

export const getInstallerProgressText = (progress?: InstallerProgressMetric) => {
  const normalizedProgress = normalizeProgress(progress);

  if (!normalizedProgress) {
    return null;
  }

  if (
    normalizedProgress.current !== null &&
    normalizedProgress.current !== undefined &&
    normalizedProgress.total !== null &&
    normalizedProgress.total !== undefined
  ) {
    const current = formatInstallerProgressValue(
      normalizedProgress.current,
      normalizedProgress.unit || undefined
    );
    const total = formatInstallerProgressValue(
      normalizedProgress.total,
      normalizedProgress.unit || undefined
    );

    if (current && total) {
      return `${current} / ${total}`;
    }
  }

  const percent = getInstallerProgressPercent(progress);
  if (percent !== null) {
    return `${percent}%`;
  }

  if (
    normalizedProgress.current !== null &&
    normalizedProgress.current !== undefined
  ) {
    return formatInstallerProgressValue(
      normalizedProgress.current,
      normalizedProgress.unit || undefined
    );
  }

  return null;
};

export const getInstallerStepInfo = (
  stepIndex?: number,
  stepTotal?: number
) => {
  const normalizedStepIndex = normalizeNumber(stepIndex);
  const normalizedStepTotal = normalizeNumber(stepTotal);

  if (
    normalizedStepIndex !== null &&
    normalizedStepTotal !== null &&
    normalizedStepIndex > 0 &&
    normalizedStepTotal > 0
  ) {
    return `${Math.min(Math.round(normalizedStepIndex), Math.round(normalizedStepTotal))}/${Math.round(normalizedStepTotal)}`;
  }

  return null;
};

export const getInstallerStepLabel = (
  t: TranslationFunction,
  step?: InstallerStepCode,
  fallback?: string
) => {
  if (step && INSTALLER_STEP_LABEL_KEYS[step]) {
    return t(INSTALLER_STEP_LABEL_KEYS[step]);
  }

  return normalizeText(fallback) || normalizeText(step) || '--';
};

export const getInstallerFailureSuggestion = (
  t: TranslationFunction,
  step?: InstallerStepCode
) => {
  if (step && INSTALLER_STEP_SUGGESTION_KEYS[step]) {
    return t(INSTALLER_STEP_SUGGESTION_KEYS[step]);
  }

  return t('node-manager.cloudregion.node.installerSuggestionGeneric');
};

export const getInstallerFailureReasonByType = (
  t: TranslationFunction,
  failureType?: InstallerFailureType | null
) => {
  if (failureType && INSTALLER_FAILURE_REASON_KEYS[failureType]) {
    return t(INSTALLER_FAILURE_REASON_KEYS[failureType]);
  }

  return null;
};

export const getInstallerFailureSuggestionByType = (
  t: TranslationFunction,
  failureType?: InstallerFailureType | null
) => {
  if (failureType && INSTALLER_FAILURE_SUGGESTION_KEYS[failureType]) {
    return t(INSTALLER_FAILURE_SUGGESTION_KEYS[failureType]);
  }

  return null;
};

export const getInstallerSummaryGuidance = (
  t: TranslationFunction,
  summary?: InstallerEventSummary | null,
  options?: {
    suppressNoInstallerEvents?: boolean;
    suppressIncompleteWhenFailedStep?: boolean;
  }
) => {
  const state = normalizeText(summary?.state);
  const guidanceKeyMap: Record<string, string> = {
    no_installer_events:
      'node-manager.cloudregion.node.installerSummaryNoEvents',
    incomplete_installer_events:
      'node-manager.cloudregion.node.installerSummaryIncomplete',
    installer_success_connectivity_pending:
      'node-manager.cloudregion.node.installerSummaryConnectivityPending',
    installer_success_connectivity_timeout:
      'node-manager.cloudregion.node.installerSummaryConnectivityTimeout',
    installer_no_report_connectivity_timeout:
      'node-manager.cloudregion.node.installerSummaryNoReportConnectivityTimeout',
    installer_success_without_detail:
      'node-manager.cloudregion.node.installerSummarySuccessWithoutDetail',
    installer_success_with_incomplete_detail:
      'node-manager.cloudregion.node.installerSummarySuccessWithIncompleteDetail',
    duplicated_events:
      'node-manager.cloudregion.node.installerSummaryDuplicatedEvents'
  };

  // When a concrete installer step already failed, "incomplete events" is just
  // telemetry incompleteness and should not replace the step-level suggestion.
  if (
    options?.suppressIncompleteWhenFailedStep &&
    (state === 'incomplete_installer_events' ||
      summary?.anomalies?.includes('incomplete_installer_events')) &&
    summary?.steps?.some((step) =>
      ['error', 'timeout'].includes(step.status || '')
    )
  ) {
    return null;
  }

  // Bootstrap/WinRM failures happen before installer events exist. In that case
  // "no installer events" is expected noise and must not override typed guidance.
  if (
    options?.suppressNoInstallerEvents &&
    (state === 'no_installer_events' ||
      summary?.anomalies?.includes('no_installer_events'))
  ) {
    const filteredState =
      state === 'no_installer_events' ? null : state;
    if (filteredState && guidanceKeyMap[filteredState]) {
      return t(guidanceKeyMap[filteredState]);
    }
    const anomaly = summary?.anomalies?.find(
      (item) => item !== 'no_installer_events' && guidanceKeyMap[item]
    );
    return anomaly ? t(guidanceKeyMap[anomaly]) : null;
  }

  if (state && guidanceKeyMap[state]) {
    return t(guidanceKeyMap[state]);
  }

  const anomaly = summary?.anomalies?.find((item) => guidanceKeyMap[item]);
  if (anomaly) {
    return t(guidanceKeyMap[anomaly]);
  }

  return null;
};

const INSTALLER_FAILURE_TIME_CONTEXT_KEYS = new Set(['node_time', 'server_time']);

const getInstallerFailureContextEntries = (
  t: TranslationFunction,
  context?: InstallerFailureContext,
  formatTime?: (value: string) => string
) => {
  if (!context) {
    return [];
  }

  return Object.entries(context)
    .map(([key, value]) => {
      if (value === null || value === undefined || value === '') {
        return null;
      }

      const labelKey = INSTALLER_FAILURE_CONTEXT_LABEL_KEYS[key as keyof InstallerFailureContext];
      const label = labelKey ? t(labelKey) : key;
      const rendered =
        formatTime &&
        INSTALLER_FAILURE_TIME_CONTEXT_KEYS.has(key) &&
        typeof value === 'string'
          ? formatTime(value)
          : `${value}`;
      return `${label}: ${rendered}`;
    })
    .filter((entry): entry is string => Boolean(entry));
};

export const getFailedInstallerStep = (steps?: LogStep[]) => {
  if (!steps?.length) {
    return null;
  }

  return [...steps]
    .reverse()
    .find((step) => ['error', 'timeout'].includes(step.status));
};

export const getInstallerFailureGuidance = (
  t: TranslationFunction,
  result?: OperationTaskResult | null,
  options?: { formatTime?: (value: string) => string }
) => {
  const failedStep = getFailedInstallerStep(result?.steps);
  const rawStep = failedStep?.details?.raw_step || failedStep?.action;
  const failure = failedStep?.details?.failure || result?.failure;
  const typedReason = getInstallerFailureReasonByType(t, failure?.type);
  const typedSuggestion = getInstallerFailureSuggestionByType(t, failure?.type);
  const stepSuggestion =
    rawStep && INSTALLER_STEP_SUGGESTION_KEYS[rawStep]
      ? getInstallerFailureSuggestion(t, rawStep)
      : null;

  // Prefer concrete runtime/installer messages over the generic "unknown" typed
  // reason so pages can show install.sh / executor output when available.
  const concreteReason = normalizeText(
    failure?.message ||
      failedStep?.details?.error ||
      failedStep?.message ||
      failure?.raw_error ||
      result?.installer_progress?.current_message ||
      null
  );
  const reason = normalizeText(
    (failure?.type && failure.type !== 'unknown' ? typedReason : null) ||
      concreteReason ||
      typedReason ||
      failure?.summary ||
      null
  );

  const contextEntries = getInstallerFailureContextEntries(
    t,
    failure?.context,
    options?.formatTime
  );

  return {
    reason,
    context: contextEntries,
    suggestion: typedSuggestion || stepSuggestion
  };
};

export const getInstallerSummaryLabel = (
  t: TranslationFunction,
  installerProgress?: InstallerProgressSummary | null
) => {
  if (!installerProgress) {
    return null;
  }

  return getInstallerStepLabel(
    t,
    installerProgress.current_step,
    installerProgress.current_message || installerProgress.current_step
  );
};

export const getInstallerSummaryProgressInfo = (
  summary?: InstallerEventSummary | null
) => {
  const completedCount = normalizeNumber(summary?.completed_count);
  const expectedCount = normalizeNumber(summary?.expected_count);
  const observedCount = normalizeNumber(summary?.observed_count);

  if (
    completedCount === null ||
    expectedCount === null ||
    expectedCount <= 0 ||
    !observedCount
  ) {
    return null;
  }

  return {
    stepInfo: `${Math.min(Math.round(completedCount), Math.round(expectedCount))}/${Math.round(expectedCount)}`,
    percent: clampNumber(
      Math.round((completedCount / expectedCount) * 100),
      0,
      100
    )
  };
};

const findLatestStepByAction = (steps: LogStep[] | undefined, action: string) => {
  if (!steps?.length) {
    return null;
  }

  return [...steps].reverse().find((step) => step.action === action) || null;
};

const CONTROLLER_INSTALL_ACTIONS = new Set([
  'credential_check',
  'run',
  'connectivity_check'
]);

export const shouldUseControllerInstallPhases = (
  result?: OperationTaskResult | null,
  displayMode?: 'controllerInstall' | 'stepList'
) => {
  if (displayMode === 'controllerInstall') {
    return true;
  }
  if (displayMode === 'stepList') {
    return false;
  }

  const normalizedResult = normalizeInstallerResult(result);
  const steps = normalizedResult?.steps || [];
  const summary = normalizedResult?.installer_summary;

  if (summary || normalizedResult?.controller_install_display) {
    return true;
  }

  return steps.some((step) =>
    CONTROLLER_INSTALL_ACTIONS.has(step.action) || !!step.details?.installer_event
  );
};

const buildDisplayResult = (
  state: ControllerInstallDisplayState,
  phase: ControllerInstallDisplayPhase,
  severity: ControllerInstallDisplaySeverity,
  installerStepsReceived: boolean
) => ({
  state,
  phase,
  severity,
  installerStepsReceived
});

export type ControllerInstallPhaseCode =
  | 'credential_validation'
  | 'command_dispatch'
  | 'installer_execution'
  | 'node_connectivity';

export type ControllerInstallPhaseStatus =
  | 'waiting'
  | 'running'
  | 'success'
  | 'warning'
  | 'error';

export type ControllerInstallPhaseDetailState =
  | 'none'
  | 'no_report'
  | 'partial'
  | 'complete';

export interface ControllerInstallPhase {
  code: ControllerInstallPhaseCode;
  status: ControllerInstallPhaseStatus;
  detailState: ControllerInstallPhaseDetailState;
  showMissingSteps: boolean;
}

export const deriveControllerInstallDisplay = (
  result?: OperationTaskResult | null
) => {
  const normalizedResult = normalizeInstallerResult(result);
  const backendDisplay = normalizeControllerInstallDisplay(
    normalizedResult?.controller_install_display
  );

  if (backendDisplay) {
    return buildDisplayResult(
      backendDisplay.state,
      backendDisplay.phase,
      backendDisplay.severity,
      !!backendDisplay.installer_steps_received
    );
  }

  const steps = normalizedResult?.steps || [];
  const summary = normalizedResult?.installer_summary;
  const installerStepsReceived = !!summary?.observed_count;
  const credentialStep = findLatestStepByAction(steps, 'credential_check');
  const commandStep = findLatestStepByAction(steps, 'run');

  if (normalizedResult?.overall_status === 'success') {
    if (summary?.state === 'installer_success_without_detail') {
      return buildDisplayResult(
        'success_without_detail',
        'node_connectivity',
        'success',
        false
      );
    }
    if (summary?.state === 'installer_success_with_incomplete_detail') {
      return buildDisplayResult(
        'success_with_incomplete_detail',
        'node_connectivity',
        'success',
        installerStepsReceived
      );
    }
    return buildDisplayResult(
      'success',
      'node_connectivity',
      'success',
      installerStepsReceived
    );
  }

  if (['error', 'timeout'].includes(credentialStep?.status || '')) {
    return buildDisplayResult(
      'credential_failed',
      'credential_validation',
      'error',
      installerStepsReceived
    );
  }

  if (['error', 'timeout'].includes(commandStep?.status || '')) {
    return buildDisplayResult(
      'command_failed',
      'command_dispatch',
      'error',
      installerStepsReceived
    );
  }

  if (commandStep?.status === 'running' && !installerStepsReceived) {
    return buildDisplayResult(
      'command_running',
      'command_dispatch',
      'processing',
      installerStepsReceived
    );
  }

  switch (summary?.state) {
    case 'installer_success_without_detail':
      return buildDisplayResult(
        'success_without_detail',
        'node_connectivity',
        'success',
        false
      );
    case 'installer_no_report_connectivity_timeout':
      return buildDisplayResult(
        'installer_no_report',
        'installer_execution',
        'error',
        false
      );
    case 'no_installer_events':
      return buildDisplayResult(
        'installer_no_report',
        'installer_execution',
        'warning',
        false
      );
    case 'incomplete_installer_events': {
      const hasFailedInstallerStep = summary.steps?.some((step) =>
        ['error', 'timeout'].includes(step.status)
      );
      return buildDisplayResult(
        hasFailedInstallerStep ? 'installer_failed' : 'installer_running',
        'installer_execution',
        hasFailedInstallerStep ? 'error' : 'processing',
        installerStepsReceived
      );
    }
    case 'installer_events_in_progress':
      return buildDisplayResult(
        normalizedResult?.connectivity_observed
          ? 'installer_finalizing'
          : 'installer_running',
        'installer_execution',
        'processing',
        installerStepsReceived
      );
    case 'installer_success_connectivity_pending':
      return buildDisplayResult(
        'connectivity_waiting',
        'node_connectivity',
        'processing',
        installerStepsReceived
      );
    case 'installer_success_connectivity_timeout':
      return buildDisplayResult(
        'connectivity_failed',
        'node_connectivity',
        'error',
        installerStepsReceived
      );
    case 'installer_success_connectivity_confirmed':
      return buildDisplayResult(
        'success',
        'node_connectivity',
        'success',
        installerStepsReceived
      );
    default:
      return buildDisplayResult(
        installerStepsReceived ? 'installer_running' : 'installer_waiting',
        'installer_execution',
        'processing',
        installerStepsReceived
      );
  }
};

const stepStatusToPhaseStatus = (
  status?: string | null
): ControllerInstallPhaseStatus => {
  if (status === 'success' || status === 'installed') {
    return 'success';
  }
  if (status === 'error' || status === 'timeout') {
    return 'error';
  }
  if (status === 'running' || status === 'installing') {
    return 'running';
  }
  return 'waiting';
};

const displaySeverityToPhaseStatus = (
  severity?: string
): ControllerInstallPhaseStatus => {
  if (severity === 'success') return 'success';
  if (severity === 'error') return 'error';
  if (severity === 'warning') return 'warning';
  if (severity === 'processing') return 'running';
  return 'waiting';
};

export const deriveControllerInstallPhases = (
  result?: OperationTaskResult | null
): ControllerInstallPhase[] => {
  const normalizedResult = normalizeInstallerResult(result);
  const steps = normalizedResult?.steps || [];
  const summary = normalizedResult?.installer_summary;
  const display = deriveControllerInstallDisplay(normalizedResult);
  const credentialStep = findLatestStepByAction(steps, 'credential_check');
  const commandStep = findLatestStepByAction(steps, 'run');
  const connectivityStep = findLatestStepByAction(steps, 'connectivity_check');
  const installerStepsReceived = !!summary?.observed_count;
  const terminalSuccess = normalizedResult?.overall_status === 'success';
  const showMissingSteps =
    !terminalSuccess &&
    summary?.state === 'incomplete_installer_events' &&
    installerStepsReceived &&
    !!summary?.missing_steps?.length;
  const commandDispatched = commandStep?.status === 'success' || installerStepsReceived;
  let installerDetailState: ControllerInstallPhaseDetailState = 'none';
  if (commandDispatched && !installerStepsReceived) {
    installerDetailState = 'no_report';
  } else if (
    commandDispatched &&
    (showMissingSteps ||
      summary?.state === 'incomplete_installer_events' ||
      summary?.state === 'installer_success_with_incomplete_detail')
  ) {
    installerDetailState = 'partial';
  } else if (commandDispatched) {
    installerDetailState = 'complete';
  }

  let installerStatus: ControllerInstallPhaseStatus;
  if (display.phase === 'installer_execution') {
    installerStatus = displaySeverityToPhaseStatus(display.severity);
  } else if (
    [
      'connectivity_waiting',
      'connectivity_failed',
      'success',
      'success_without_detail',
      'success_with_incomplete_detail'
    ].includes(
      display.state
    )
  ) {
    installerStatus = display.state === 'success_without_detail' ? 'warning' : 'success';
  } else {
    installerStatus = installerStepsReceived ? 'running' : 'waiting';
  }

  return [
    {
      code: 'credential_validation',
      status: stepStatusToPhaseStatus(credentialStep?.status),
      detailState: 'none',
      showMissingSteps: false
    },
    {
      code: 'command_dispatch',
      status: installerStepsReceived
        ? 'success'
        : stepStatusToPhaseStatus(commandStep?.status),
      detailState: 'none',
      showMissingSteps: false
    },
    {
      code: 'installer_execution',
      status: installerStatus,
      detailState: installerDetailState,
      showMissingSteps
    },
    {
      code: 'node_connectivity',
      status: normalizedResult?.connectivity_observed
        ? 'success'
        : stepStatusToPhaseStatus(connectivityStep?.status),
      detailState: 'none',
      showMissingSteps: false
    }
  ];
};

export const CONTROLLER_INSTALL_PHASE_LABEL_KEYS: Record<
  ControllerInstallPhaseCode,
  string
> = {
  credential_validation: 'node-manager.cloudregion.node.installPhaseCredential',
  command_dispatch: 'node-manager.cloudregion.node.installPhaseCommand',
  installer_execution: 'node-manager.cloudregion.node.installPhaseInstaller',
  node_connectivity: 'node-manager.cloudregion.node.installPhaseConnectivity'
};

export const CONTROLLER_INSTALL_STATE_LABEL_KEYS: Partial<
  Record<ControllerInstallDisplayState, string>
> = {
  waiting: 'node-manager.cloudregion.node.installStateWaiting',
  credential_failed: 'node-manager.cloudregion.node.installStateCredentialFailed',
  command_running: 'node-manager.cloudregion.node.installStateCommandRunning',
  command_failed: 'node-manager.cloudregion.node.installStateCommandFailed',
  installer_waiting: 'node-manager.cloudregion.node.installStateInstallerWaiting',
  installer_no_report: 'node-manager.cloudregion.node.installStateInstallerNoReport',
  installer_running: 'node-manager.cloudregion.node.installStateInstallerRunning',
  installer_finalizing: 'node-manager.cloudregion.node.installStateInstallerFinalizing',
  installer_failed: 'node-manager.cloudregion.node.installStateInstallerFailed',
  connectivity_waiting: 'node-manager.cloudregion.node.installStateConnectivityWaiting',
  connectivity_failed: 'node-manager.cloudregion.node.installStateConnectivityFailed',
  success: 'node-manager.cloudregion.node.installStateSuccess',
  success_without_detail:
    'node-manager.cloudregion.node.installStateSuccessWithoutDetail',
  success_with_incomplete_detail:
    'node-manager.cloudregion.node.installStateSuccessWithIncompleteDetail'
};

export const getControllerInstallPhaseLabel = (
  t: TranslationFunction,
  phase: ControllerInstallPhaseCode
) => t(CONTROLLER_INSTALL_PHASE_LABEL_KEYS[phase] || phase);

export const getControllerInstallDisplayLabel = (
  t: TranslationFunction,
  display: ReturnType<typeof deriveControllerInstallDisplay>
) => {
  const labelKey = CONTROLLER_INSTALL_STATE_LABEL_KEYS[display.state];
  return labelKey ? t(labelKey) : display.state;
};
