import React from 'react';
import { ReloadOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';

interface RefreshIconButtonProps {
  loading?: boolean;
  disabled?: boolean;
  onClick: () => void;
  className?: string;
  title?: string;
  variant?: 'text' | 'outlined' | 'borderless';
}

const RefreshIconButton: React.FC<RefreshIconButtonProps> = ({
  loading = false,
  disabled = false,
  onClick,
  className = '',
  title,
  variant = 'outlined',
}) => {
  const { t } = useTranslation();
  const label = title ?? t('common.refresh');
  const variantClassName = variant === 'outlined'
    ? 'border border-[var(--color-border-1)] bg-[var(--color-bg-1)] hover:border-[var(--color-primary)] hover:bg-[var(--color-fill-1)]'
    : 'border-0 bg-transparent hover:bg-[var(--color-fill-1)]';
  return (
    <button
      type="button"
      className={`inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-full text-[13px] text-[var(--color-primary)] transition disabled:cursor-not-allowed disabled:opacity-60 ${variantClassName} ${className}`}
      onClick={onClick}
      disabled={disabled || loading}
      aria-label={label}
      title={label}
    >
      <ReloadOutlined className={loading ? 'animate-spin' : ''} />
    </button>
  );
};

export default RefreshIconButton;
