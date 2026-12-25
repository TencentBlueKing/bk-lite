'use client';

import React from 'react';
import { ArrowLeftOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';

interface SideMenuShellProps {
  children: React.ReactNode;
  intro?: React.ReactNode;
  showBackButton?: boolean;
  showProgress?: boolean;
  taskProgressComponent?: React.ReactNode;
  onBackButtonClick?: () => void;
  className?: string;
  introClassName?: string;
  navClassName?: string;
  /** 默认关闭。模块侧栏与右侧内容是两块工作面，中间留 12px。只有明确要贴齐时才传 true。 */
  flush?: boolean;
}

const SideMenuShell: React.FC<SideMenuShellProps> = ({
  children,
  intro,
  showBackButton = true,
  showProgress = false,
  taskProgressComponent,
  onBackButtonClick,
  className = '',
  introClassName = '',
  navClassName = '',
  flush = false,
}) => {
  const { t } = useTranslation();
  return (
    <aside className={`w-[216px] flex flex-shrink-0 flex-col h-full ${flush ? 'border-r border-[var(--color-border)]' : 'pr-3'} ${className}`.trim()}>
      {intro && (
        <div className={`${flush ? 'border-b border-[var(--color-border)]' : 'mb-3 rounded-lg'} min-h-[80px] p-4 ${introClassName}`.trim()}>
          {intro}
        </div>
      )}
      <nav className={`flex-1 relative ${flush ? '' : 'rounded-lg'} ${navClassName}`.trim()}>
        {children}
        {showProgress && taskProgressComponent}
        {showBackButton && (
          <button
            type="button"
            className="absolute bottom-4 left-4 flex items-center py-2 rounded-md text-sm"
            onClick={onBackButtonClick}
            aria-label={t('common.back')}
          >
            <ArrowLeftOutlined className="mr-2" />
          </button>
        )}
      </nav>
    </aside>
  );
};

export default SideMenuShell;
