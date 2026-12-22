import { Progress } from 'antd';

const parsePercent = (value: unknown) => {
  const parsed = Number.parseFloat(String(value ?? '').replace('%', ''));
  return Number.isNaN(parsed) ? 0 : parsed;
};

function ratioProgress(value: unknown, strokeColor: string) {
  const percent = parsePercent(value);

  return (
    <div className="flex min-w-[112px] items-center gap-2">
      <Progress
        percent={percent}
        size="small"
        showInfo={false}
        strokeColor={strokeColor}
        trailColor="rgba(0, 0, 0, 0.06)"
        className="mb-0 min-w-0 flex-1"
      />
      <span className="min-w-[44px] text-xs text-[var(--color-text-2)]">
        {String(value || '--')}
      </span>
    </div>
  );
}

export const renderRatioProgress = (value: unknown) => ratioProgress(value, '#1677ff');
export const renderErrorRatio = (value: unknown) => ratioProgress(value, '#f5222d');

function renderLevel(value: unknown, showFatal: boolean) {
  const text = String(value || '').toUpperCase();
  const colorMap: Record<string, { text: string; background: string }> = {
    ERROR: { text: '#f5222d', background: 'rgba(245, 34, 45, 0.12)' },
    WARN: { text: '#fa8c16', background: 'rgba(250, 140, 22, 0.12)' },
    WARNING: { text: '#fa8c16', background: 'rgba(250, 140, 22, 0.12)' },
    INFO: { text: '#1677ff', background: 'rgba(22, 119, 255, 0.12)' },
    ...(showFatal ? { FATAL: { text: '#722ed1', background: 'rgba(114, 46, 209, 0.12)' } } : {})
  };
  const colors = colorMap[text] || {
    text: '#5a6d7f',
    background: 'rgba(90, 109, 127, 0.12)'
  };

  return (
    <span
      className="inline-flex items-center rounded px-2 py-0.5 text-xs font-medium"
      style={{ color: colors.text, backgroundColor: colors.background }}
    >
      {text || '--'}
    </span>
  );
}

export const renderLogLevel = (value: unknown) => renderLevel(value, true);
export const renderEsLevel = (value: unknown) => renderLevel(value, false);
