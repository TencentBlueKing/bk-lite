import React from 'react';
import { useTranslation } from '@/utils/i18n';
import type { ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import { formatPeriodCompare, resolveGaugeInput } from '@/app/ops-analysis/utils/compareQuery';

const TONE_COLOR = {
  up: 'var(--color-fail)',
  down: 'var(--color-success)',
  flat: 'var(--color-text-3)',
};

interface GaugePeriodCompareProps {
  config?: Pick<ValueConfig,
    'compare' | 'compareMode' | 'selectedFields' | 'scalarCalc' | 'decimalPlaces' | 'unit'
  >;
  current: number | null;
  baselineData?: unknown;
}

const GaugePeriodCompare: React.FC<GaugePeriodCompareProps> = ({
  config,
  current,
  baselineData,
}) => {
  const { t } = useTranslation();
  if (!config?.compare) {
    return null;
  }
  const { numericValue: baseline } = resolveGaugeInput(baselineData, config);
  const compared = formatPeriodCompare({
    current,
    baseline,
    compareMode: config.compareMode,
    decimalPlaces: config.decimalPlaces,
    unitLabel: config.unit,
  });

  return (
    <div
      data-testid="gauge-compare"
      className="pointer-events-none absolute inset-x-0 bottom-1 z-10 flex items-center justify-center gap-1 overflow-hidden"
    >
      <span className="min-w-0 truncate text-(--color-text-3)" style={{ fontSize: 12 }}>
        {t('dashboard.comparePreviousShortLabel')}
      </span>
      <span className="shrink-0 font-semibold" style={{ color: TONE_COLOR[compared.tone], fontSize: 12 }}>
        {compared.text}
      </span>
    </div>
  );
};

export default GaugePeriodCompare;
