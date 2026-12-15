'use client';

import React from 'react';
import { FullscreenExitOutlined, FullscreenOutlined } from '@ant-design/icons';
import { Button, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useAppViewFullscreen } from '@/components/app-view-fullscreen';

const GuideShell = ({ children }: { children: React.ReactNode }) => {
  const { t } = useTranslation();
  const { isFullscreen, enterFullscreen, exitFullscreen } = useAppViewFullscreen();
  const label = isFullscreen ? t('common.exitFullscreen') : t('common.fullscreen');

  return (
    <div className={isFullscreen ? 'guide-shell-full fixed inset-0 z-[80] flex flex-col bg-[var(--color-bg-1)]' : 'relative'}>
      {isFullscreen ? (
        <style>{'.guide-shell-full .guide-scroll{max-height:none !important;overflow:visible !important;}'}</style>
      ) : null}
      <div className={`flex justify-end ${isFullscreen ? 'px-4 pt-3' : 'absolute right-0 top-0 z-10'}`}>
        <Tooltip title={label}>
          <Button
            type="text"
            aria-label={label}
            icon={isFullscreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />}
            onClick={isFullscreen ? exitFullscreen : enterFullscreen}
          />
        </Tooltip>
      </div>
      <div className={isFullscreen ? 'min-h-0 flex-1 overflow-auto px-6 pb-8' : ''}>
        {children}
      </div>
    </div>
  );
};

export default GuideShell;
