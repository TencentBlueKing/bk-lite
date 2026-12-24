'use client';

import React, { useState } from 'react';
import { Button } from 'antd';
import { useTranslation } from '@/utils/i18n';
import {
  formatSuppressionTime,
  SuppressionTimeConfig,
  suppressionWindows,
} from '@/app/alarm/utils/shieldDisplay';

interface SuppressionTimeCellProps {
  value: SuppressionTimeConfig | null | undefined;
}

const SuppressionTimeCell: React.FC<SuppressionTimeCellProps> = ({ value }) => {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const windows = suppressionWindows(value);

  if (windows.length <= 1) {
    return <>{formatSuppressionTime(value, t)}</>;
  }

  return (
    <div>
      <div>
        {formatSuppressionTime(windows[0], t)}
        {' '}
        {t('settings.shieldDisplay.moreWindows', '等 {count} 段', { count: windows.length })}
      </div>
      <Button type="link" size="small" className="px-0" onClick={() => setExpanded((open) => !open)}>
        {expanded
          ? t('settings.shieldDisplay.collapseWindows', '收起')
          : t('settings.shieldDisplay.expandWindows', '展开')}
      </Button>
      {expanded ? (
        <div className="mt-1 flex flex-col gap-1 text-[var(--color-text-2)]">
          {windows.map((window, index) => (
            <div key={index}>{formatSuppressionTime(window, t)}</div>
          ))}
        </div>
      ) : null}
    </div>
  );
};

export default SuppressionTimeCell;
