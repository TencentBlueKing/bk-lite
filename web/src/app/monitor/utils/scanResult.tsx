import { StatusToneBadge, StatusTone } from '@/app/monitor/utils/statusTone';

type Translate = (key: string, fallback?: string, vars?: Record<string, unknown>) => string;

const SCAN_RESULT_TONE: Record<string, StatusTone> = {
  ok: 'success',
  below_threshold: 'success',
  zero_hit: 'warning',
  no_instance: 'warning',
  locked: 'warning',
  failed: 'fail'
};

const KNOWN_STAGES = ['pre_check', 'query', 'detect', 'persist', 'notify'];
const KNOWN_REASONS = ['query_timeout', 'timeout', 'business_error', 'locked', 'no_instance'];

export function ScanResultBadge({ result, t }: { result?: string | null; t: Translate }) {
  if (!result) return <>--</>;
  return (
    <StatusToneBadge
      tone={SCAN_RESULT_TONE[result] || 'neutral'}
      label={t(`monitor.events.scanResult.${result}`)}
    />
  );
}

export function scanStageText(stage: unknown, t: Translate): string {
  const value = String(stage || '');
  return KNOWN_STAGES.includes(value) ? t(`monitor.events.scanStage.${value}`) : value || '--';
}

export function scanReasonText(detail: Record<string, unknown>, t: Translate): string {
  const code = String(detail.reason_code || '');
  if (KNOWN_REASONS.includes(code)) return t(`monitor.events.scanReason.${code}`);
  return String(detail.error_type || code || '--');
}

export function scanNextStep(result: string | null | undefined, t: Translate): string {
  return result ? t(`monitor.events.scanNextStep.${result}`) : '';
}
