'use client';

import React from 'react';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { Alert, Switch, Input, InputNumber, Button, Select, Checkbox, Radio, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import PermissionWrapper from '@/components/permission';

const LABEL_CLASS = 'mr-4 flex w-40 shrink-0 items-center gap-1 text-xs leading-5';

function FieldLabel({
  htmlFor,
  hint,
  children,
  className = '',
}: {
  htmlFor?: string;
  hint?: string;
  children: React.ReactNode;
  className?: string;
}) {
  const label = htmlFor ? <label htmlFor={htmlFor}>{children}</label> : <span>{children}</span>;
  return (
    <div className={`${LABEL_CLASS} ${className}`}>
      {label}
      {hint ? (
        <Tooltip title={hint}>
          <span className="inline-flex cursor-help text-[var(--color-text-3)]" aria-label={hint}>
            <QuestionCircleOutlined />
          </span>
        </Tooltip>
      ) : null}
    </div>
  );
}

function SectionHeading({
  id,
  hint,
  children,
}: {
  id?: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-center gap-2">
      <span className="h-3.5 w-1 shrink-0 rounded-full bg-[var(--color-primary)]" aria-hidden />
      <h3 id={id} className="text-[13px] font-semibold text-[var(--color-text-1)]">{children}</h3>
      {hint ? (
        <Tooltip title={hint}>
          <span className="inline-flex cursor-help text-[var(--color-text-3)]" aria-label={hint}>
            <QuestionCircleOutlined />
          </span>
        </Tooltip>
      ) : null}
    </div>
  );
}

type InitialPasswordMode = 'fixed' | 'random' | 'none';

const DEFAULT_OTP_RECOMMENDED_APPS = [
  'Microsoft Authenticator',
  'FreeOTP',
  'Google Authenticator',
];

interface LoginSettingsProps {
  otpEnabled: boolean;
  gmTransportSlot?: React.ReactNode;
  otpWhitelist: string[];
  otpRecommendedApps: string[];
  otpUsers: Array<{ value: string; label: string }>;
  loginExpiredTime: string;
  passwordExpiration: string;
  passwordComplexity: string[];
  minimumLength: string;
  maximumLength: string;
  loginAttempts: string;
  lockDuration: string;
  reminderDays: string;
  initialPasswordConfigured: boolean;
  initialPasswordRequired: boolean;
  initialPasswordEditing: boolean;
  initialPassword: string;
  confirmInitialPassword: string;
  initialPasswordMode: InitialPasswordMode;
  initialPasswordEmailChannelId: string;
  emailChannels: Array<{ id: number; name: string }>;
  emailChannelsError: boolean;
  loading: boolean;
  disabled?: boolean;
  onOtpChange: (checked: boolean) => void;
  onOtpWhitelistChange: (value: string[]) => void;
  onOtpRecommendedAppsChange: (value: string[]) => void;
  onLoginExpiredTimeChange: (value: string) => void;
  onPasswordExpirationChange: (value: string) => void;
  onPasswordComplexityChange: (value: string[]) => void;
  onMinimumLengthChange: (value: string) => void;
  onMaximumLengthChange: (value: string) => void;
  onLoginAttemptsChange: (value: string) => void;
  onLockDurationChange: (value: string) => void;
  onReminderDaysChange: (value: string) => void;
  onInitialPasswordModeChange: (mode: InitialPasswordMode) => void;
  onInitialPasswordEmailChannelChange: (value: string) => void;
  onRetryEmailChannels: () => void;
  onStartInitialPasswordChange: () => void;
  onInitialPasswordChange: (value: string) => void;
  onConfirmInitialPasswordChange: (value: string) => void;
  onSave: () => void;
}

const LoginSettings: React.FC<LoginSettingsProps> = ({
  otpEnabled,
  gmTransportSlot = null,
  otpWhitelist,
  otpRecommendedApps,
  otpUsers,
  loginExpiredTime,
  passwordExpiration,
  passwordComplexity,
  minimumLength,
  maximumLength,
  loginAttempts,
  lockDuration,
  reminderDays,
  initialPasswordConfigured,
  initialPasswordRequired,
  initialPasswordEditing,
  initialPassword,
  confirmInitialPassword,
  initialPasswordMode,
  initialPasswordEmailChannelId,
  emailChannels,
  emailChannelsError,
  loading,
  disabled = false,
  onOtpChange,
  onOtpWhitelistChange,
  onOtpRecommendedAppsChange,
  onLoginExpiredTimeChange,
  onPasswordExpirationChange,
  onPasswordComplexityChange,
  onMinimumLengthChange,
  onMaximumLengthChange,
  onLoginAttemptsChange,
  onLockDurationChange,
  onReminderDaysChange,
  onInitialPasswordModeChange,
  onInitialPasswordEmailChannelChange,
  onRetryEmailChannels,
  onStartInitialPasswordChange,
  onInitialPasswordChange,
  onConfirmInitialPasswordChange,
  onSave
}) => {
  const { t } = useTranslation();
  const otpRecommendedAppOptions = Array.from(new Set([...DEFAULT_OTP_RECOMMENDED_APPS, ...otpRecommendedApps])).map((app) => ({
    value: app,
    label: app,
  }));
  const initialPasswordEmailChannelSelector = (
    <>
      <div className="flex items-center">
        <FieldLabel hint={t('system.security.initialPasswordEmailChannelNotice')}>
          {t('system.security.initialPasswordEmailChannel')}
        </FieldLabel>
        <Select
          className="w-72"
          value={initialPasswordEmailChannelId || undefined}
          onChange={onInitialPasswordEmailChannelChange}
          disabled={disabled || loading}
          placeholder={t('system.security.initialPasswordEmailChannelPlaceholder')}
          options={emailChannels.map((channel) => ({ value: String(channel.id), label: channel.name }))}
        />
      </div>
      {emailChannelsError && (
        <div className="ml-44 max-w-72">
          <Alert
            type="error"
            showIcon
            message={t('system.security.initialPasswordEmailChannelLoadFailed')}
            action={<Button type="link" size="small" onClick={onRetryEmailChannels}>{t('system.security.initialPasswordEmailChannelRetry')}</Button>}
          />
        </div>
      )}
    </>
  );

  return (
    <div className="mb-4 rounded-lg bg-[var(--color-bg)] p-4">
      <section className="mb-6 space-y-4" aria-labelledby="login-settings-heading">
        <SectionHeading id="login-settings-heading">{t('system.security.loginSettings')}</SectionHeading>
        <div className="flex items-start">
          <FieldLabel htmlFor="otp-enabled" hint={t('system.security.otpEnableHint')} className="pt-0.5">
            {t('system.security.otpSetting')}
          </FieldLabel>
          <div className="min-w-0 max-w-xl flex-1">
            <Switch
              id="otp-enabled"
              size="small"
              checked={otpEnabled}
              onChange={onOtpChange}
              loading={loading}
              disabled={disabled}
            />
          </div>
        </div>
        {otpEnabled && (
          <>
            <div className="flex items-start">
              <FieldLabel htmlFor="otp-whitelist" hint={t('system.security.otpWhitelistHint')} className="pt-1">
                {t('system.security.otpWhitelist')}
              </FieldLabel>
              <div className="min-w-0 max-w-xl flex-1 space-y-2">
                <Select
                  id="otp-whitelist"
                  mode="multiple"
                  className="w-full"
                  showSearch
                  optionFilterProp="label"
                  value={otpWhitelist}
                  onChange={onOtpWhitelistChange}
                  disabled={disabled || loading}
                  options={otpUsers}
                  placeholder={t('system.security.otpWhitelistPlaceholder')}
                  maxTagCount="responsive"
                  aria-describedby="otp-whitelist-help"
                />
                <p id="otp-whitelist-help" className="text-xs leading-5 text-[var(--color-text-2)]">
                  {otpWhitelist.length
                    ? t('system.security.otpWhitelistCount', undefined, { count: otpWhitelist.length })
                    : t('system.security.otpWhitelistCountZero')}
                </p>
              </div>
            </div>
            <div className="flex items-start">
              <FieldLabel htmlFor="otp-recommended-apps" hint={t('system.security.otpRecommendedAppsHint')} className="pt-1">
                {t('system.security.otpRecommendedApps')}
              </FieldLabel>
              <div className="min-w-0 max-w-xl flex-1 space-y-2">
                <Select
                  id="otp-recommended-apps"
                  mode="tags"
                  className="w-full"
                  value={otpRecommendedApps}
                  onChange={onOtpRecommendedAppsChange}
                  disabled={disabled || loading}
                  status={otpRecommendedApps.length ? undefined : 'error'}
                  aria-required
                  aria-invalid={!otpRecommendedApps.length}
                  placeholder={t('system.security.otpRecommendedAppsPlaceholder')}
                  options={otpRecommendedAppOptions}
                  aria-describedby={otpRecommendedApps.length ? undefined : 'otp-recommended-apps-error'}
                />
                {!otpRecommendedApps.length && (
                  <p id="otp-recommended-apps-error" className="text-xs leading-5 text-[var(--color-fail)]" role="alert">
                    {t('system.security.otpRecommendedAppsRequired')}
                  </p>
                )}
                <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-fill-1)] px-3 py-2">
                  <p className="text-xs leading-5 text-[var(--color-text-1)]">
                    {otpRecommendedApps.length === 1
                      ? t('system.security.otpAppsPreviewSingle')
                      : otpRecommendedApps.length
                        ? t('system.security.otpAppsPreviewMultiple')
                        : t('system.security.otpAppsEmptyPreview')}
                  </p>
                  {otpRecommendedApps.length > 0 && (
                    <ul className="mt-1 list-none pl-0 text-xs leading-5 text-[var(--color-text-2)]">
                      {otpRecommendedApps.map((app) => (
                        <li key={app} className="truncate" title={app}>{app}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>
          </>
        )}
        {gmTransportSlot}
        <div className="flex items-center">
          <FieldLabel>{t('system.security.loginExpiredTime')}</FieldLabel>
          <InputNumber
            stringMode
            min="0.1"
            step="0.1"
            value={loginExpiredTime}
            onChange={(value) => onLoginExpiredTimeChange(value || '24')}
            disabled={disabled || loading}
            addonAfter={t('system.security.hours')}
            className="w-[180px]"
          />
        </div>
      </section>

      <section className="mb-6 space-y-4 border-t border-[var(--color-border-1)] pt-5" aria-labelledby="password-settings-heading">
        <SectionHeading id="password-settings-heading">{t('system.security.passwordSettings')}</SectionHeading>
          <div className="flex items-center">
            <FieldLabel>{t('system.security.passwordLengthRange')}</FieldLabel>
            <div className="flex items-center gap-2">
              <Select
                value={minimumLength}
                onChange={onMinimumLengthChange}
                disabled={disabled || loading}
                className="w-20"
                options={[
                  { value: '8', label: '8' },
                  { value: '10', label: '10' },
                  { value: '12', label: '12' },
                ]}
              />
              <span className="text-xs">{t('system.security.to')}</span>
              <Select
                value={maximumLength}
                onChange={onMaximumLengthChange}
                disabled={disabled || loading}
                className="w-20"
                options={[
                  { value: '16', label: '16' },
                  { value: '18', label: '18' },
                  { value: '20', label: '20' },
                  { value: '24', label: '24' },
                  { value: '32', label: '32' },
                ]}
              />
            </div>
          </div>
          <div className="flex items-start">
            <FieldLabel className="mt-1">{t('system.security.passwordComplexity')}</FieldLabel>
            <Checkbox.Group
              value={passwordComplexity}
              onChange={onPasswordComplexityChange}
              disabled={disabled || loading}
            >
              <div className="flex flex-col gap-2">
                <Checkbox value="uppercase">{t('system.security.requireUppercase')}</Checkbox>
                <Checkbox value="lowercase">{t('system.security.requireLowercase')}</Checkbox>
                <Checkbox value="digit">{t('system.security.requireDigit')}</Checkbox>
                <Checkbox value="special">{t('system.security.requireSpecial')}</Checkbox>
              </div>
            </Checkbox.Group>
          </div>
          <div className="flex items-center">
            <FieldLabel>{t('system.security.passwordExpiration')}</FieldLabel>
            <Select
              value={passwordExpiration}
              onChange={onPasswordExpirationChange}
              disabled={disabled || loading}
              className="w-[180px]"
              options={[
                { value: '30', label: t('system.security.oneMonth') },
                { value: '90', label: t('system.security.threeMonths') },
                { value: '180', label: t('system.security.sixMonths') },
                { value: '365', label: t('system.security.oneYear') },
                { value: '0', label: t('system.security.permanent') },
              ]}
            />
          </div>
          <div className="flex items-center">
            <FieldLabel>{t('system.security.loginAttempts')}</FieldLabel>
            <Select
              value={loginAttempts}
              onChange={onLoginAttemptsChange}
              disabled={disabled || loading}
              className="w-[180px]"
              options={[
                { value: '3', label: t('system.security.threeTimes') },
                { value: '5', label: t('system.security.fiveTimes') },
              ]}
            />
          </div>
          <div className="flex items-center">
            <FieldLabel>{t('system.security.lockDuration')}</FieldLabel>
            <InputNumber
              min="60"
              value={lockDuration}
              onChange={(value) => onLockDurationChange(value?.toString() || '180')}
              disabled={disabled || loading}
              addonAfter={t('system.security.seconds')}
              className="w-[180px]"
            />
          </div>
          <div className="flex items-center">
            <FieldLabel>{t('system.security.reminderDays')}</FieldLabel>
            <InputNumber
              min="1"
              max="30"
              value={reminderDays}
              onChange={(value) => onReminderDaysChange(value?.toString() || '7')}
              disabled={disabled || loading}
              addonAfter={t('system.security.days')}
              className="w-[180px]"
            />
          </div>

      </section>

      <section className="space-y-4 border-t border-[var(--color-border-1)] pt-5" aria-labelledby="initial-password-heading">
        <SectionHeading
          id="initial-password-heading"
          hint={t('system.security.newUserInitialPasswordDescription')}
        >
          {t('system.security.newUserInitialPassword')}
        </SectionHeading>

        <div className="flex items-center">
          <FieldLabel hint={initialPasswordMode === 'none' ? t('system.security.initialPasswordNoneNotice') : undefined}>
            {t('system.security.initialPasswordModeLabel')}
          </FieldLabel>
          <Radio.Group
            value={initialPasswordMode}
            onChange={(event) => onInitialPasswordModeChange(event.target.value as InitialPasswordMode)}
            disabled={disabled || loading}
          >
            <Radio value="fixed">{t('system.security.initialPasswordModeFixed')}</Radio>
            <Radio value="random">{t('system.security.initialPasswordModeRandom')}</Radio>
            <Radio value="none">{t('system.security.initialPasswordModeNone')}</Radio>
          </Radio.Group>
        </div>

        {initialPasswordMode === 'random' && (
          initialPasswordEmailChannelSelector
        )}

        {initialPasswordMode === 'fixed' && (
          <>
            {initialPasswordConfigured && !initialPasswordRequired && !initialPasswordEditing && (
              <div className="flex items-center">
                <FieldLabel>{t('system.security.initialPassword')}</FieldLabel>
                <span className="inline-flex items-center gap-2 text-xs text-[var(--color-text-2)]">
                  <span>{t('system.security.initialPasswordConfigured')}</span>
                  <Button type="link" size="small" className="p-0" onClick={onStartInitialPasswordChange}>
                    {t('system.security.changeInitialPassword')}
                  </Button>
                </span>
              </div>
            )}
            {initialPasswordEmailChannelSelector}
            {(initialPasswordRequired || !initialPasswordConfigured || initialPasswordEditing) && (
              <>
                {initialPasswordRequired && (
                  <div className="flex">
                    <span className="text-xs mr-4 w-40 shrink-0" />
                    <div className="text-xs text-[var(--color-warning)]">{t('system.security.initialPasswordReentryRequired')}</div>
                  </div>
                )}
                <div className="flex items-center">
                  <FieldLabel hint={t('system.security.initialPasswordDeliveryNotice')}>
                    {t('system.security.initialPassword')}
                  </FieldLabel>
                  <Input.Password
                    className="w-72"
                    value={initialPassword}
                    onChange={(event) => onInitialPasswordChange(event.target.value)}
                    disabled={disabled || loading}
                    autoComplete="new-password"
                    placeholder={t('system.security.initialPasswordPlaceholder')}
                  />
                </div>
                <div className="flex items-center">
                  <FieldLabel>{t('system.security.confirmInitialPassword')}</FieldLabel>
                  <Input.Password
                    className="w-72"
                    value={confirmInitialPassword}
                    onChange={(event) => onConfirmInitialPasswordChange(event.target.value)}
                    disabled={disabled || loading}
                    autoComplete="new-password"
                    placeholder={t('system.security.confirmInitialPasswordPlaceholder')}
                  />
                </div>
              </>
            )}
          </>
        )}
      </section>

      <div className="mt-6 flex justify-end border-t border-[var(--color-border-1)] pt-4">
        <PermissionWrapper requiredPermissions={['Edit']}>
          <Button
            type="primary"
            onClick={onSave}
            loading={loading}
          >
            {t('common.save')}
          </Button>
        </PermissionWrapper>
      </div>
    </div>
  );
};

export default LoginSettings;
