'use client';

import { useEffect, useState } from 'react';
import { Button } from 'antd';
import { LoadingOutlined } from '@ant-design/icons';
import { requestLegacyThirdLoginAuthorize } from '@/utils/legacyThirdLogin';
import { useTranslation } from '@/utils/i18n';
import { PORTAL_HOME_PATH } from '@/utils/route';
import { isScreenModeEnabled, withScreenQuery } from '@/console-layout';
import { resolvePostLoginHref } from '@/app/ops-analysis/utils/homepageLanding';
import SigninPageFrame from './login-auth/SigninPageFrame';
import SigninClient from './SigninClient';

interface LegacyThirdLoginAuthorizeBridgeProps {
  callbackUrl?: string;
  thirdLoginCode: string;
  token?: string;
  searchParams?: {
    callbackUrl: string;
    error: string;
    third_login?: string;
    thirdLogin?: string;
    popup?: string;
    screen?: string;
  };
  signinErrors?: Record<string | 'default', string>;
}

const MANUAL_CONTINUE_DELAY_MS = 3000;

export default function LegacyThirdLoginAuthorizeBridge({
  callbackUrl,
  thirdLoginCode,
  token,
  searchParams,
  signinErrors,
}: LegacyThirdLoginAuthorizeBridgeProps) {
  const { t } = useTranslation();
  const [targetUrl, setTargetUrl] = useState<string | null>(null);
  const [showContinue, setShowContinue] = useState(false);
  const [showSignin, setShowSignin] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setShowContinue(true);
    }, MANUAL_CONTINUE_DELAY_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;

    const redirect = async () => {
      const authorized = token
        ? await requestLegacyThirdLoginAuthorize({
          callbackUrl: callbackUrl || PORTAL_HOME_PATH,
          thirdLoginCode,
          token,
        })
        : { status: 'rejected' as const };
      if (cancelled) {
        return;
      }
      if (authorized.status === 'unauthenticated') {
        setShowSignin(true);
        return;
      }
      const url = authorized.status === 'redirect' ? authorized.url : PORTAL_HOME_PATH;
      const landed = await resolvePostLoginHref(url, token, window.location.origin);
      const nextUrl = withScreenQuery(
        landed,
        isScreenModeEnabled(window.location.search),
        window.location.origin,
      );
      setTargetUrl(nextUrl);
      window.location.replace(nextUrl);
    };

    void redirect();
    return () => {
      cancelled = true;
    };
  }, [callbackUrl, thirdLoginCode, token]);

  if (showSignin) {
    return (
      <SigninClient
        searchParams={searchParams ?? {
          callbackUrl: callbackUrl || PORTAL_HOME_PATH,
          error: '',
        }}
        signinErrors={signinErrors}
      />
    );
  }

  return (
    <SigninPageFrame title={t('signin.legacyThirdLogin.title')}>
      <div className="text-center" aria-live="polite">
        <LoadingOutlined
          aria-hidden
          className="text-xl text-(--color-primary)"
        />
        <p className="mt-3 text-sm text-(--color-text-3)">
          {t('signin.legacyThirdLogin.returning')}
        </p>
        {showContinue ? (
          <Button
            type="link"
            className="mt-1 px-0"
            onClick={() => {
              window.location.replace(
                withScreenQuery(
                  targetUrl || PORTAL_HOME_PATH,
                  isScreenModeEnabled(window.location.search),
                  window.location.origin,
                ),
              );
            }}
          >
            {t('signin.legacyThirdLogin.continue')}
          </Button>
        ) : null}
      </div>
    </SigninPageFrame>
  );
}
