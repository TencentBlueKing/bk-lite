'use client';

import { createContext, useContext, useState, ReactNode, useEffect, useMemo, useRef } from 'react';
import { IntlProvider } from 'react-intl';
import { ConfigProvider } from 'antd';
import dayjs from 'dayjs';
import { useTranslation } from '@/utils/i18n';
import Spin from '@/components/spin';
import { getStoredLocale, normalizeLocale, persistLocale } from '@/utils/userPreferences';
import { htmlLangFromLocale } from '@/utils/htmlLang';
import { createLatestRequestGuard } from '@/context/latestRequestGuard';
import { locales, LocaleKey } from '@/constants/locales';
import { dayjsLocales } from '@/constants/dayjsLocales';

const LocaleContext = createContext<{
  locale: string;
  setLocale: (locale: string) => void;
    } | undefined>(undefined);

export const LocaleProvider = ({ children }: { children: ReactNode }) => {
  const [locale, setLocale] = useState('en');
  const [messages, setMessages] = useState<Record<string, string>>({});
  const [isLoading, setIsLoading] = useState(true);
  const [requestGuard] = useState(createLatestRequestGuard);
  const normalizedLocale = normalizeLocale(locale);
  const antdLocale = useMemo(
    () => locales[normalizedLocale as LocaleKey] || locales.en,
    [normalizedLocale]
  );

  useEffect(() => {
    let cancelled = false;
    const savedLocale = getStoredLocale();
    setLocale(savedLocale);
    setIsLoading(true);
    fetchLocaleMessages(savedLocale).finally(() => {
      if (!cancelled) {
        setIsLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    return () => requestGuard.invalidate();
  }, [requestGuard]);

  useEffect(() => {
    dayjs.locale(dayjsLocales[normalizedLocale as LocaleKey] || dayjsLocales.en);
  }, [normalizedLocale]);

  useEffect(() => {
    if (isLoading) {
      return;
    }
    document.documentElement.lang = htmlLangFromLocale(normalizedLocale);
  }, [isLoading, normalizedLocale]);

  const fetchLocaleMessages = async (locale: string) => {
    const requestId = requestGuard.begin();
    try {
      const response = await fetch(`/api/locales?locale=${locale}`, { cache: 'no-store' });
      if (!response.ok) {
        throw new Error(`Failed to fetch locale ${locale} from api`);
      }
      const data = await response.json();
      requestGuard.commitIfCurrent(requestId, () => setMessages(data));
    } catch (error) {
      console.error('Failed to load locale messages form api:', error);
    }
  };

  const changeLocale = (newLocale: string) => {
    const normalizedLocale = normalizeLocale(newLocale);
    setLocale(normalizedLocale);
    persistLocale(normalizedLocale);
    fetchLocaleMessages(normalizedLocale);
  };

  return (
    <LocaleContext.Provider value={{ locale, setLocale: changeLocale }}>
      {isLoading ? (
        <Spin fullscreen />
      ) : (
        <IntlProvider
          locale={locale}
          messages={messages as any}
          onError={(err) => {
            if ((err as { code?: string }).code === 'MISSING_TRANSLATION') {
              return;
            }
            console.error(err);
          }}
        >
          <ConfigProvider locale={antdLocale}>{children}</ConfigProvider>
        </IntlProvider>
      )}
    </LocaleContext.Provider>
  );
};

export const useLocale = () => {
  const context = useContext(LocaleContext);
  const { t } = useTranslation();

  if (context === undefined) {
    throw new Error(t('common.useLocaleError'));
  }
  return context;
};

export const useLocaleFromSearch = () => {
  const { setLocale } = useLocale();
  const setLocaleRef = useRef(setLocale);
  setLocaleRef.current = setLocale;

  useEffect(() => {
    const locale = new URLSearchParams(window.location.search).get('locale');
    if (locale) {
      setLocaleRef.current(locale);
    }
  }, []);
};
