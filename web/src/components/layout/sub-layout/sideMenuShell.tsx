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
}) => {
  const { t } = useTranslation();
  return (
    <aside className={`w-[216px] pr-3 flex flex-shrink-0 flex-col h-full ${className}`.trim()}>
      {intro && (
        <div className={`mb-3 min-h-[80px] rounded-lg p-4 ${introClassName}`.trim()}>
          {intro}
        </div>
      )}
      <nav className={`flex-1 relative rounded-lg ${navClassName}`.trim()}>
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
