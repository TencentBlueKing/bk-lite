'use client';

import { useEffect, useRef, useState } from 'react';
import { usePathname, useSearchParams } from 'next/navigation';
import { message } from 'antd';

import { installPageContextBridge } from '@/components/ai-page-context/registry';
import { dispatchCompletedToolResult } from '@/components/ai-tool-results/registry';
import { bumpAnalysisTurn } from '@/app/ops-analysis/utils/analysisWriteIdentity';
import {
  APP_VIEW_FULLSCREEN_EVENT,
  isAppViewFullscreenActive,
} from '@/components/app-view-fullscreen';
import { isScreenModeEnabled } from '@/console-layout';
import { useAuth } from '@/context/auth';
import { useClientData } from '@/context/client';
import { useUserInfoContext } from '@/context/userInfo';
import { getStoredLocale } from '@/utils/userPreferences';
import { useTranslation } from '@/utils/i18n';

import {
  hasOpsPilotClientAccess,
  lastWebchatStorageKey,
  shouldKeepGlobalWebchat,
} from './visibility';
import { WEBCHAT_ASSET_VERSION } from './asset-version';
import './global-webchat.css';

const WEBCHAT_SCRIPT_URL = `/webchat/webchat.js?v=${WEBCHAT_ASSET_VERSION}`;
const WEBCHAT_STYLE_URL = `/webchat/style.css?v=${WEBCHAT_ASSET_VERSION}`;
const WEBCHAT_ROOT_ID = 'webchat-root';
const MANAGE_AGENTS_URL = '/opspilot/studio';

const PLATFORM = {
  applicationsUrl: '/api/proxy/opspilot/skill_channel/platform/',
  webchatWidthUrl: '/api/proxy/opspilot/skill_channel/platform/width/',
  sessionsUrl: '/api/proxy/opspilot/skill_channel/conversations/?channel_id={channelId}',
  feedbackUrl: '/api/proxy/opspilot/skill_channel/conversations/messages/{messageId}/feedback/?channel_id={channelId}',
  messagesUrl: '/api/proxy/opspilot/skill_channel/conversations/messages/?session_id={sessionId}',
  deleteSessionUrl: '/api/proxy/opspilot/skill_channel/conversations/delete/',
  conversationRunsUrl: '/api/proxy/opspilot/conversation_runs',
  chatUrlTemplate: '/api/proxy/opspilot/skill_channel/{channelId}/chat/',
  interruptUrl: '/api/proxy/opspilot/bot_mgmt/interrupt_chat_flow_execution/',
  approvalUrl: '/api/proxy/opspilot/bot_mgmt/submit_approval/',
  choiceUrl: '/api/proxy/opspilot/bot_mgmt/submit_choice/',
  credentials: 'include' as const,
};

interface WebChatPlatformConfig {
  apiKey?: string;
  credentials?: RequestCredentials;
  placeholder?: string;
  locale?: 'zh' | 'en';
  position: 'bottom-right';
  platform: typeof PLATFORM & { storageKey: string };
  userId: string;
  teamId: string;
  canManageAgents?: boolean;
  manageAgentsUrl?: string;
  collectContext?: (hint?: { message?: string }) => Promise<unknown>;
  onToolResult?: (result: { toolCallId: string; toolCallName: string; content: string }) => void;
  onStreamingStop?: () => void;
}

interface WebChatBrowserApi {
  default: (config: WebChatPlatformConfig, elementId: string | null) => void;
  destroy?: () => void;
}

declare global {
  interface Window {
    WebChat?: WebChatBrowserApi;
  }
}

const ensureStylesheet = () => {
  const existing = document.querySelector<HTMLLinkElement>(
    'link[data-bk-global-webchat="style"]',
  );
  if (existing) {
    return existing;
  }

  const stylesheet = document.createElement('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = WEBCHAT_STYLE_URL;
  stylesheet.dataset.bkGlobalWebchat = 'style';
  document.head.appendChild(stylesheet);
  return stylesheet;
};

const getOrCreateScript = () => {
  const expected = new URL(WEBCHAT_SCRIPT_URL, window.location.origin).href;
  const existing = document.querySelector<HTMLScriptElement>(
    'script[data-bk-global-webchat="script"]',
  );
  if (existing?.src === expected) {
    return existing;
  }
  existing?.remove();
  delete window.WebChat;

  const script = document.createElement('script');
  script.src = WEBCHAT_SCRIPT_URL;
  script.async = true;
  script.dataset.bkGlobalWebchat = 'script';
  document.body.appendChild(script);
  return script;
};

const destroyWebChat = () => {
  window.WebChat?.destroy?.();
  document.getElementById(WEBCHAT_ROOT_ID)?.remove();
  document.documentElement.style.setProperty('--bk-webchat-dock-width', '0px');
};

const GlobalWebchat = () => {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const { token, isAuthenticated, isCheckingAuth } = useAuth();
  const { clientData, appConfigList, loading, appConfigLoading } = useClientData();
  const { userId, selectedGroup, isSuperUser, loading: userInfoLoading } = useUserInfoContext();
  const { t } = useTranslation();
  const loadErrorMessage = t('common.loadFailed');
  // WebChat 是独立打包的通用包，只能通过 config 传语言；这里与 LocaleProvider 同源。
  const webchatLocale: 'zh' | 'en' = getStoredLocale() === 'en' ? 'en' : 'zh';
  const chatPlaceholder = t('webchat.inputPlaceholder', '请输入消息...');
  const apps = appConfigList.length > 0 ? appConfigList : clientData;
  const mountedRef = useRef(false);
  const [appViewFullscreen, setAppViewFullscreen] = useState(false);

  useEffect(() => {
    const sync = () => setAppViewFullscreen(isAppViewFullscreenActive());
    sync();
    window.addEventListener(APP_VIEW_FULLSCREEN_EVENT, sync);
    return () => window.removeEventListener(APP_VIEW_FULLSCREEN_EVENT, sync);
  }, []);

  const shouldMount = shouldKeepGlobalWebchat({
    authenticated: isAuthenticated && !isCheckingAuth,
    clientLoading: loading || appConfigLoading,
    userInfoLoading,
    hasOpsPilotAccess: hasOpsPilotClientAccess(apps),
    pathname,
    alreadyMounted: mountedRef.current,
    screenMode: isScreenModeEnabled(searchParams),
    appViewFullscreen,
  });
  mountedRef.current = shouldMount;

  const teamId = String(selectedGroup?.id || 'default');
  const resolvedUserId = userId || 'anonymous';
  const storageKey = lastWebchatStorageKey(resolvedUserId, teamId);

  useEffect(() => {
    if (!shouldMount || !token) {
      destroyWebChat();
      return undefined;
    }

    let active = true;
    let hasFailed = false;
    const stylesheet = ensureStylesheet();
    let stylesheetReady =
      stylesheet.dataset.loadState === 'loaded' || Boolean(stylesheet.sheet);
    const script = getOrCreateScript();
    let scriptReady = Boolean(window.WebChat);

    const initialize = () => {
      if (
        !active
        || hasFailed
        || !stylesheetReady
        || !scriptReady
        || document.getElementById(WEBCHAT_ROOT_ID)
        || !window.WebChat
      ) {
        return;
      }

      window.WebChat.default(
        {
          apiKey: token,
          credentials: 'include',
          placeholder: chatPlaceholder,
          locale: webchatLocale,
          position: 'bottom-right',
          platform: {
            ...PLATFORM,
            storageKey,
          },
          userId: resolvedUserId,
          teamId,
          canManageAgents: isSuperUser,
          manageAgentsUrl: MANAGE_AGENTS_URL,
          collectContext: async (hint) => {
            installPageContextBridge();
            if (hint?.message) bumpAnalysisTurn();
            return window.__BK_AI_PAGE_CONTEXT__?.collect(hint) ?? null;
          },
          onToolResult: (result) => {
            dispatchCompletedToolResult(result);
          },
          onStreamingStop: () => {
            bumpAnalysisTurn();
          },
        },
        null,
      );
    };

    const handleStylesheetLoad = () => {
      stylesheet.dataset.loadState = 'loaded';
      stylesheetReady = true;
      initialize();
    };
    const handleScriptLoad = () => {
      script.dataset.loadState = 'loaded';
      scriptReady = true;
      initialize();
    };
    const handleResourceError = (event: Event) => {
      const resource = event.currentTarget;
      if (resource instanceof HTMLElement) {
        resource.remove();
      }
      if (active && !hasFailed) {
        hasFailed = true;
        destroyWebChat();
        message.error(loadErrorMessage);
      }
    };

    stylesheet.addEventListener('load', handleStylesheetLoad);
    stylesheet.addEventListener('error', handleResourceError);
    script.addEventListener('load', handleScriptLoad);
    script.addEventListener('error', handleResourceError);
    initialize();

    return () => {
      active = false;
      stylesheet.removeEventListener('load', handleStylesheetLoad);
      stylesheet.removeEventListener('error', handleResourceError);
      script.removeEventListener('load', handleScriptLoad);
      script.removeEventListener('error', handleResourceError);
      destroyWebChat();
    };
  }, [shouldMount, token, storageKey, resolvedUserId, teamId, isSuperUser, loadErrorMessage, chatPlaceholder, webchatLocale]);

  return null;
};

export default GlobalWebchat;
