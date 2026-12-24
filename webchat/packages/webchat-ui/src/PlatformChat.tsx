'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  PlatformAccessDeniedError,
  createPlatformSessionId,
  fillUrlTemplate,
  formatSessionTime,
  isPersistedPlatformSession,
  isPlatformDraftSession,
  isPlatformMode,
  lastSessionStorageKey,
  mergePlatformCurrentApp,
  PLATFORM_DOCK_CHAT_MIN_WIDTH,
  PLATFORM_DOCK_CHAT_WIDTH,
  clampPlatformDockChatWidth,
  nextPlatformDockChatWidth,
  platformDockInsetWidth,
  platformHistoryRailDockWidth,
  clampFabPosition,
  DEFAULT_FAB_POSITION,
  fabPositionStorageKey,
  moveFabPosition,
  readFabPosition,
  shouldTreatAsFabDrag,
  writeFabPosition,
  readLastSelection,
  removePlatformSession,
  resolvePlatformSelection,
  sessionTitleFromUserContent,
  shouldFetchPlatformMessages,
  shouldRefreshPlatformSessions,
  shouldShowPlatformLauncher,
  WEBCHAT_APPS_CHANGED_EVENT,
  WEBCHAT_DOCK_INSET_VAR,
  writeLastSelection,
  type Message,
  type PlatformApplication,
  type PlatformContract,
  type PlatformSession,
  type ChatState,
  type LlmContextUsage,
} from '@webchat/core';
import type { ChatProps, ForkDraft } from './chatProps';
import type { SessionAttachmentFile } from './sessionFiles';
import { WC } from './chrome';
import { ConversationSkeleton } from './components/ConversationSkeleton';
import { SessionFileBar } from './components/SessionFileBar';
import { useTranslator, WebChatLocaleProvider } from './useTranslator';
import {
  deletePlatformSession,
  fetchPlatformLaunch,
  fetchPlatformMessages,
  fetchPlatformSessions,
  interruptPlatformChat,
  savePlatformWebchatWidth,
  saveAnswerFeedback,
} from './platform/api';

const Chat = React.lazy(async () => {
  const mod = await import('./Chat');
  return { default: mod.Chat };
});

interface MountedChatSession {
  id: string;
  appId: string;
  messages: Message[];
  draft?: ForkDraft;
  usage: LlmContextUsage | null;
}

// 每个对话保留自己的流、消息和回调归属，隐藏对话仍可完成执行。
function PlatformSessionChat({
  session,
  onSessionStateChange,
  onSessionMessageReceived,
  onSessionFilesChange,
  ...props
}: Omit<ChatProps, 'onSessionFilesChange'> & {
  session: MountedChatSession;
  onSessionStateChange: (id: string, from: ChatState, to: ChatState) => void;
  onSessionMessageReceived: (id: string, message: Message) => void;
  onSessionFilesChange: (id: string, files: SessionAttachmentFile[]) => void;
}) {
  const stateRef = useRef<ChatState>('idle');
  const onStateChange = useCallback((state: ChatState) => {
    const from = stateRef.current;
    stateRef.current = state;
    onSessionStateChange(session.id, from, state);
  }, [onSessionStateChange, session.id]);
  const onMessageReceived = useCallback((message: Message) => {
    onSessionMessageReceived(session.id, message);
  }, [onSessionMessageReceived, session.id]);
  const onFilesChange = useCallback((files: SessionAttachmentFile[]) => {
    onSessionFilesChange(session.id, files);
  }, [onSessionFilesChange, session.id]);
  const includeReceipt = Boolean(props.onAnswerFeedback);
  const customData = useMemo(() => ({
    session_id: session.id,
    ...(includeReceipt ? { include_message_receipt: true } : {}),
  }), [session.id, includeReceipt]);
  return (
    <Chat
      {...props}
      customData={customData}
      initialMessages={session.messages}
      initialDraft={session.draft}
      initialContextUsage={session.usage}
      onStateChange={onStateChange}
      onMessageReceived={onMessageReceived}
      onSessionFilesChange={onFilesChange}
    />
  );
}

const HISTORY_RAIL_FULL = 320;

export interface PlatformChatProps extends ChatProps {
  platform: PlatformContract;
  userId?: string;
  teamId?: string;
  onAccessDenied?: () => void;
  /** Super-admin (or equivalent) may see an empty-state guide. Non-managers hide the FAB. */
  canManageAgents?: boolean;
  /** Host console path for publishing agents. WebChat does not hardcode this. */
  manageAgentsUrl?: string;
}

const QuietIcon: React.FC<{
  title: string;
  onClick: () => void;
  active?: boolean;
  onAccent?: boolean;
  children: React.ReactNode;
}> = React.memo(({ title, onClick, active, onAccent, children }) => (
  <button
    type="button"
    title={title}
    aria-label={title}
    aria-pressed={active}
    onClick={onClick}
    onMouseDown={(event) => event.stopPropagation()}
    className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md border-none hover:bg-[var(--color-fill-2,#f4f5f8)]"
    style={{
      color: onAccent ? WC.onPrimary : active ? WC.indigo : WC.muted,
      background: active
        ? onAccent
          ? WC.onPrimaryHover
          : WC.primaryBg
        : 'transparent',
    }}
  >
    {children}
  </button>
));
QuietIcon.displayName = 'QuietIcon';

const HistoryRail: React.FC<{
  items: PlatformSession[];
  sessionId: string | null;
  loading: boolean;
  wide: boolean;
  dockWidth: number;
  onSelect: (id: string) => void;
  canDelete: (id: string) => boolean;
  confirmingDeleteId: string | null;
  deletingId: string | null;
  onRequestDelete: (id: string) => void;
  onConfirmDelete: (id: string) => void;
  onCancelDelete: () => void;
}> = React.memo(({
  items,
  sessionId,
  loading,
  wide,
  dockWidth,
  onSelect,
  canDelete,
  confirmingDeleteId,
  deletingId,
  onRequestDelete,
  onConfirmDelete,
  onCancelDelete,
}) => {
  const t = useTranslator();
  const [tip, setTip] = useState<{ text: string; top: number; left: number } | null>(null);

  const hideTip = useCallback(() => setTip(null), []);

  const showTip = useCallback((event: React.SyntheticEvent<HTMLButtonElement>, text: string) => {
    const titleEl = event.currentTarget.querySelector('[data-session-title]');
    if (!(titleEl instanceof HTMLElement) || titleEl.scrollWidth <= titleEl.clientWidth) {
      setTip(null);
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    setTip({
      text,
      top: rect.top + rect.height / 2,
      left: rect.right + 8,
    });
  }, []);

  return (
    <aside
      className="flex min-h-0 flex-shrink-0 flex-col self-stretch overflow-hidden"
      style={{
        width: wide ? HISTORY_RAIL_FULL : dockWidth,
        background: WC.historyRail,
        borderRight: `1px solid ${WC.botBorder}`,
      }}
      aria-label={t('sessions.accessibleName', '历史会话')}
    >
      <div className="flex-shrink-0 px-3 py-2.5 text-xs" style={{ color: WC.muted }}>
        {t('sessions.title', '历史对话')}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-2" onScroll={hideTip}>
        {loading ? (
          <p className="px-2 py-2 text-xs" style={{ color: WC.muted }}>
            {t('sessions.loading', '加载中…')}
          </p>
        ) : items.length === 0 ? (
          <p className="px-2 py-2 text-xs" style={{ color: WC.muted }}>
            {t('sessions.empty', '暂无会话')}
          </p>
        ) : (
          items.map((session) => {
            const active = session.id === sessionId;
            const time = formatSessionTime(session.updatedAt, Date.now(), t);
            const confirming = confirmingDeleteId === session.id;
            const deleting = deletingId === session.id;
            return (
              <div
                key={session.id}
                className="group mb-0.5 flex items-start gap-1 rounded-md px-2 py-2"
                style={{
                  background: active ? WC.primaryBg : 'transparent',
                  color: active ? WC.indigo : WC.botText,
                }}
              >
                <button
                  type="button"
                  aria-label={session.title}
                  onClick={() => onSelect(session.id)}
                  onMouseEnter={(event) => showTip(event, session.title)}
                  onMouseLeave={hideTip}
                  onFocus={(event) => showTip(event, session.title)}
                  onBlur={hideTip}
                  className="min-w-0 flex-1 border-none bg-transparent p-0 text-left"
                  style={{ color: active ? WC.indigo : WC.botText }}
                >
                  <div data-session-title className="truncate text-[13px] leading-[18px]">
                    {session.title}
                  </div>
                  {time ? (
                    <div className="mt-1 text-[10px] leading-4" style={{ color: WC.dim }}>
                      {time}
                    </div>
                  ) : null}
                </button>
                {canDelete(session.id) ? (
                  confirming ? (
                    <div className="flex flex-shrink-0 items-center gap-1 pt-0.5">
                      <button
                        type="button"
                        disabled={deleting}
                        onClick={() => onConfirmDelete(session.id)}
                        className="border-none bg-transparent p-0 text-[11px]"
                        style={{ color: WC.fail }}
                      >
                        {deleting ? t('sessions.deleting', '删除中') : t('sessions.delete', '删除')}
                      </button>
                      <button
                        type="button"
                        disabled={deleting}
                        onClick={onCancelDelete}
                        className="border-none bg-transparent p-0 text-[11px]"
                        style={{ color: WC.muted }}
                      >
                        {t('common.cancel', '取消')}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      title={t('sessions.deleteConfirmTitle', '删除会话')}
                      aria-label={t('sessions.deleteConfirmTitle', '删除会话')}
                      onClick={() => onRequestDelete(session.id)}
                      className="mt-0.5 flex h-6 w-6 flex-shrink-0 cursor-pointer items-center justify-center rounded border-none opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100"
                      style={{ color: WC.dim, background: 'transparent' }}
                    >
                      <svg
                        width="14"
                        height="14"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      >
                        <path d="M3 6h18" />
                        <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
                        <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                        <line x1="10" x2="10" y1="11" y2="17" />
                        <line x1="14" x2="14" y1="11" y2="17" />
                      </svg>
                    </button>
                  )
                ) : null}
              </div>
            );
          })
        )}
      </div>
      {tip
        ? createPortal(
            <div
              role="tooltip"
              className="pointer-events-none fixed z-[2100] max-w-[240px] rounded-md px-2.5 py-1.5 text-[12px] leading-[18px]"
              style={{
                top: tip.top,
                left: tip.left,
                transform: 'translateY(-50%)',
                background: WC.botText,
                color: WC.white,
                boxShadow: WC.shadow,
              }}
            >
              {tip.text}
            </div>,
            document.body
          )
        : null}
    </aside>
  );
});
HistoryRail.displayName = 'HistoryRail';

function webchatAssetUrl(fileName: string): string {
  if (typeof document === 'undefined') {
    return `/webchat/${fileName}`;
  }
  const script = document.querySelector<HTMLScriptElement>(
    'script[data-bk-global-webchat="script"], script[src*="webchat.js"]'
  );
  if (!script?.src) {
    return `/webchat/${fileName}`;
  }
  const url = new URL(fileName, script.src);
  url.search = new URL(script.src).search;
  return url.toString();
}

function currentViewport(): { width: number; height: number } {
  if (typeof window === 'undefined') {
    return { width: 1280, height: 800 };
  }
  return { width: window.innerWidth, height: window.innerHeight };
}

const FabLauncher = React.forwardRef<
  HTMLDivElement,
  {
    onOpen: () => void;
    storage?: Pick<Storage, 'getItem' | 'setItem'> | null;
    storageKey: string;
  }
>(({ onOpen, storage, storageKey }, ref) => {
  const t = useTranslator();
  const webpSrc = webchatAssetUrl('fab-whaledou.webp');
  const pngSrc = webchatAssetUrl('fab-whaledou.png');
  const [position, setPosition] = useState(() =>
    clampFabPosition(readFabPosition(storage, storageKey) ?? DEFAULT_FAB_POSITION, currentViewport())
  );
  const [dragging, setDragging] = useState(false);
  const positionRef = useRef(position);
  positionRef.current = position;
  const dragRef = useRef<{
    startX: number;
    startY: number;
    start: { right: number; bottom: number };
    moved: boolean;
  } | null>(null);
  const ignoreClickRef = useRef(false);

  useEffect(() => {
    setPosition(
      clampFabPosition(readFabPosition(storage, storageKey) ?? DEFAULT_FAB_POSITION, currentViewport())
    );
  }, [storage, storageKey]);

  useEffect(() => {
    const onResize = () => {
      setPosition((current) => clampFabPosition(current, currentViewport()));
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  useEffect(() => {
    const applyMove = (clientX: number, clientY: number) => {
      const drag = dragRef.current;
      if (!drag) {
        return;
      }
      const dx = clientX - drag.startX;
      const dy = clientY - drag.startY;
      if (!drag.moved && !shouldTreatAsFabDrag(dx, dy)) {
        return;
      }
      drag.moved = true;
      setDragging(true);
      const next = moveFabPosition(drag.start, { dx, dy }, currentViewport());
      positionRef.current = next;
      setPosition(next);
    };
    const finishDrag = () => {
      const drag = dragRef.current;
      if (!drag) {
        return;
      }
      dragRef.current = null;
      if (drag.moved) {
        ignoreClickRef.current = true;
        setDragging(false);
        writeFabPosition(storage, storageKey, positionRef.current);
      }
    };
    const onMove = (event: PointerEvent | MouseEvent) => {
      applyMove(event.clientX, event.clientY);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('mousemove', onMove);
    window.addEventListener('pointerup', finishDrag);
    window.addEventListener('mouseup', finishDrag);
    window.addEventListener('pointercancel', finishDrag);
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('pointerup', finishDrag);
      window.removeEventListener('mouseup', finishDrag);
      window.removeEventListener('pointercancel', finishDrag);
    };
  }, [storage, storageKey]);

  const beginDrag = (clientX: number, clientY: number) => {
    ignoreClickRef.current = false;
    dragRef.current = {
      startX: clientX,
      startY: clientY,
      start: positionRef.current,
      moved: false,
    };
  };

  const onPointerDown = (event: React.PointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0) {
      return;
    }
    beginDrag(event.clientX, event.clientY);
  };

  const onMouseDown = (event: React.MouseEvent<HTMLButtonElement>) => {
    if (event.button !== 0 || dragRef.current) {
      return;
    }
    beginDrag(event.clientX, event.clientY);
  };

  const onClick = (event: React.MouseEvent<HTMLButtonElement>) => {
    if (ignoreClickRef.current) {
      event.preventDefault();
      ignoreClickRef.current = false;
      return;
    }
    onOpen();
  };

  return (
    <div
      ref={ref}
      className="fixed z-[1200] select-none"
      style={{ right: position.right, bottom: position.bottom }}
    >
      <button
        type="button"
        title={t('chat.floatingDragHint', '打开对话，按住可拖动')}
        aria-label={t('chat.openConversation', '打开对话')}
        onClick={onClick}
        onPointerDown={onPointerDown}
        onMouseDown={onMouseDown}
        className={`wc-fab-launcher${dragging ? ' is-dragging' : ''}`}
      >
        <picture>
          <source srcSet={webpSrc} type="image/webp" media="(prefers-reduced-motion: no-preference)" />
          <img src={pngSrc} alt="" width={72} height={72} draggable={false} />
        </picture>
      </button>
    </div>
  );
});
FabLauncher.displayName = 'FabLauncher';

const PlatformChatInner = React.memo(React.forwardRef<HTMLDivElement, PlatformChatProps>((props, ref) => {
  const {
    platform,
    userId = 'anonymous',
    teamId = 'default',
    onAccessDenied,
    canManageAgents,
    manageAgentsUrl,
    apiKey,
    credentials,
    requestHeaders,
    onClose,
    onStreamingStop,
    onStateChange,
    showFullscreenButton = true,
    ...chatProps
  } = props;

  const t = useTranslator();
  const requestInit = useMemo(
    () => ({
      apiKey,
      credentials: credentials ?? platform.credentials ?? 'include',
      headers: { ...(platform.headers || {}), ...(requestHeaders || {}) },
    }),
    [apiKey, credentials, platform.credentials, platform.headers, requestHeaders]
  );

  const storagePrefix = platform.storageKey || 'webchat:platform';
  const storageKey = lastSessionStorageKey(storagePrefix, userId, teamId);
  // Session/app selection stays in localStorage. Dock open/collapsed is
  // in-memory only so new windows and refreshes always start as FAB.
  // After the first open, keep Chat mounted and only toggle visibility on
  // close — unmounting would drop in-memory draft messages.
  const storage = typeof window === 'undefined' ? null : window.localStorage;

  const [apps, setApps] = useState<PlatformApplication[]>([]);
  const [sessions, setSessions] = useState<PlatformSession[]>([]);
  const [currentApp, setCurrentApp] = useState<PlatformApplication | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [mountedChats, setMountedChats] = useState<MountedChatSession[]>([]);
  const [messagesLoading, setMessagesLoading] = useState(true);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [appMenuOpen, setAppMenuOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [filePanelOpen, setFilePanelOpen] = useState(false);
  const [filesBySession, setFilesBySession] = useState<Record<string, SessionAttachmentFile[]>>({});
  const sessionFiles = filesBySession[sessionId || ''] || [];
  const handleSessionFilesChange = useCallback((id: string, files: SessionAttachmentFile[]) => {
    setFilesBySession(current => ({ ...current, [id]: files }));
  }, []);
  const [collapsed, setCollapsed] = useState(true);
  const [hasOpened, setHasOpened] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [draftTitles, setDraftTitles] = useState<Record<string, string>>({});
  const [chatWidth, setChatWidth] = useState(PLATFORM_DOCK_CHAT_WIDTH);
  const [resizing, setResizing] = useState(false);
  const chatWidthRef = useRef(chatWidth);
  chatWidthRef.current = chatWidth;
  const sideOpen = historyOpen || filePanelOpen;
  const historyOpenRef = useRef(sideOpen);
  historyOpenRef.current = sideOpen;
  const [viewportWidth, setViewportWidth] = useState(() =>
    typeof window === 'undefined' ? 0 : window.innerWidth
  );
  const dockRailWidth = platformHistoryRailDockWidth(viewportWidth);
  const resizingRef = useRef(false);
  const resizeCleanupRef = useRef<(() => void) | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const loadedSessionIdRef = useRef<string | null>(null);
  const appsLoadGenerationRef = useRef(0);
  const onAccessDeniedRef = useRef(onAccessDenied);
  onAccessDeniedRef.current = onAccessDenied;

  const persistSelection = useCallback(
    (appId: string, nextSessionId: string) => {
      writeLastSelection(storage, storageKey, { appId, sessionId: nextSessionId });
    },
    [storage, storageKey]
  );

  const reloadApps = useCallback(
    async (options?: { showLoading?: boolean }) => {
      const generation = ++appsLoadGenerationRef.current;
      if (options?.showLoading) {
        setLoading(true);
      }
      try {
        const launch = await fetchPlatformLaunch(platform, requestInit);
        if (generation !== appsLoadGenerationRef.current) return;
        setApps(launch.applications);
        if (!resizingRef.current) {
          setChatWidth(
            clampPlatformDockChatWidth(launch.webchatWidth, window.innerWidth, historyOpenRef.current)
          );
        }
        const stored = readLastSelection(storage, storageKey);
        setCurrentApp((prev) => mergePlatformCurrentApp(launch.applications, prev, stored));
        setForbidden(false);
      } catch (error) {
        if (generation !== appsLoadGenerationRef.current) return;
        if (error instanceof PlatformAccessDeniedError) {
          setForbidden(true);
          onAccessDeniedRef.current?.();
        } else if (options?.showLoading) {
          setApps([]);
          setCurrentApp(null);
        }
      } finally {
        if (generation === appsLoadGenerationRef.current) {
          setLoading(false);
        }
      }
    },
    [platform, requestInit, storage, storageKey]
  );
  const reloadAppsRef = useRef(reloadApps);
  reloadAppsRef.current = reloadApps;

  useEffect(() => {
    void reloadApps({ showLoading: true });
  }, [reloadApps]);

  useEffect(() => {
    const refresh = () => {
      void reloadAppsRef.current({ showLoading: false });
    };
    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        refresh();
      }
    };
    window.addEventListener(WEBCHAT_APPS_CHANGED_EVENT, refresh);
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      window.removeEventListener(WEBCHAT_APPS_CHANGED_EVENT, refresh);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, []);

  const currentAppId = currentApp?.id;
  const currentChannelId = currentApp?.channelId;
  const feedbackUrl = platform.feedbackUrl;
  const pendingForks = useRef(new Map<string, ForkDraft>());
  const [failedForkId, setFailedForkId] = useState<string>();
  const selection = useRef({ currentAppId, sessionId });
  selection.current = { currentAppId, sessionId };
  const mountedChat = mountedChats.find(chat => chat.appId === currentAppId && chat.id === sessionId);

  useEffect(() => {
    pendingForks.current.clear();
    setFailedForkId(undefined);
    setMountedChats([]);
    setFilesBySession({});
    setDraftTitles({});
  }, [currentAppId]);

  useEffect(() => {
    let cancelled = false;
    async function loadSessions() {
      if (!currentAppId || !currentChannelId) {
        setSessions([]);
        setSessionId(null);
        return;
      }
      try {
        const nextSessions = await fetchPlatformSessions(
          platform,
          { channelId: currentChannelId },
          requestInit
        );
        if (cancelled) return;
        setSessions(nextSessions);
        const stored = readLastSelection(storage, storageKey);
        const resolved = resolvePlatformSelection(
          [{ id: currentAppId, name: '', channelId: currentChannelId }],
          nextSessions,
          stored
        );
        const nextId = resolved.sessionId || createPlatformSessionId();
        setSessionId(nextId);
        persistSelection(currentAppId, nextId);
      } catch {
        if (cancelled) return;
        const nextSessionId = createPlatformSessionId();
        setSessions([]);
        setSessionId(nextSessionId);
      }
    }
    void loadSessions();
    return () => {
      cancelled = true;
    };
  }, [currentAppId, currentChannelId, persistSelection, platform, requestInit, storage, storageKey]);

  useEffect(() => {
    let cancelled = false;
    async function loadMessages() {
      if (!sessionId || !currentAppId) {
        loadedSessionIdRef.current = null;
        if (!currentAppId) {
          setMessagesLoading(false);
        }
        return;
      }
      if (mountedChat) {
        loadedSessionIdRef.current = sessionId;
        setMessagesLoading(false);
        return;
      }
      const draft = pendingForks.current.get(sessionId);
      if (draft && failedForkId === sessionId) return;
      const mountChat = (messages: Message[], usage: LlmContextUsage | null) => {
        pendingForks.current.delete(sessionId);
        setMountedChats(current => current.some(chat => chat.appId === currentAppId && chat.id === sessionId)
          ? current
          : [...current, { id: sessionId, appId: currentAppId, messages, usage, draft }]);
      };
      if (!draft && isPlatformDraftSession(sessionId, sessions)) {
        loadedSessionIdRef.current = sessionId;
        setMessagesLoading(false);
        mountChat([], null);
        return;
      }
      if (
        !draft && !shouldFetchPlatformMessages({
          sessionId,
          loadedSessionId: loadedSessionIdRef.current,
          sessions,
        })
      ) {
        loadedSessionIdRef.current = sessionId;
        setMessagesLoading(false);
        mountChat([], null);
        return;
      }
      setMessagesLoading(true);
      try {
        const next = await fetchPlatformMessages(platform, sessionId, requestInit);
        if (!cancelled) {
          loadedSessionIdRef.current = sessionId;
          mountChat(next.messages, next.usage);
        }
      } catch {
        if (!cancelled && draft) {
          setFailedForkId(sessionId);
        } else if (!cancelled) {
          loadedSessionIdRef.current = sessionId;
          mountChat([], null);
        }
      } finally {
        if (!cancelled) {
          setMessagesLoading(false);
        }
      }
    }
    void loadMessages();
    return () => {
      cancelled = true;
    };
  }, [currentAppId, failedForkId, mountedChat, platform, requestInit, sessionId, sessions]);

  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setAppMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, []);

  const chatUrl = currentApp
    ? fillUrlTemplate(platform.chatUrlTemplate, {
        channelId: currentApp.channelId,
      })
    : undefined;

  const handleNewChat = useCallback(() => {
    if (!currentAppId) return;
    const nextSessionId = createPlatformSessionId();
    loadedSessionIdRef.current = nextSessionId;
    setSessionId(nextSessionId);
    setMessagesLoading(false);
    persistSelection(currentAppId, nextSessionId);
  }, [currentAppId, persistSelection]);

  const handleSelectApp = useCallback((app: PlatformApplication) => {
    setAppMenuOpen(false);
    if (app.id === currentAppId) return;
    setCurrentApp(app);
    setSessions([]);
    loadedSessionIdRef.current = null;
    setSessionId(null);
    setMessagesLoading(true);
  }, [currentAppId]);

  const handleSelectSession = useCallback((id: string) => {
    setConfirmingDeleteId(null);
    if (id === sessionId) return;
    loadedSessionIdRef.current = null;
    setSessionId(id);
    setMessagesLoading(
      shouldFetchPlatformMessages({
        sessionId: id,
        loadedSessionId: null,
        sessions,
      })
    );
    if (currentAppId) persistSelection(currentAppId, id);
  }, [currentAppId, persistSelection, sessionId, sessions]);

  const handleDeleteSession = useCallback(
    async (id: string) => {
      const persisted = isPersistedPlatformSession(id, sessions);
      if (persisted) {
        if (!platform.deleteSessionUrl) {
          return;
        }
        setDeletingId(id);
        try {
          await deletePlatformSession(platform, id, requestInit);
        } catch {
          setDeletingId(null);
          return;
        }
        setDeletingId(null);
      }
      const next = removePlatformSession(sessions, id, sessionId);
      setSessions(next.sessions);
      pendingForks.current.delete(id);
      setMountedChats(current => current.filter(chat => chat.id !== id));
      setDraftTitles(current => {
        const nextTitles = { ...current };
        delete nextTitles[id];
        return nextTitles;
      });
      setFilesBySession(current => {
        const nextFiles = { ...current };
        delete nextFiles[id];
        return nextFiles;
      });
      setConfirmingDeleteId(null);
      if (next.currentId !== null || !currentAppId) {
        return;
      }
      const nextSessionId = createPlatformSessionId();
      loadedSessionIdRef.current = nextSessionId;
      setSessionId(nextSessionId);
      setMessagesLoading(false);
      persistSelection(currentAppId, nextSessionId);
    },
    [currentAppId, persistSelection, platform, requestInit, sessionId, sessions]
  );

  const handleStreamingStop = useCallback(() => {
    void interruptPlatformChat(platform, requestInit);
    onStreamingStop?.();
  }, [onStreamingStop, platform, requestInit]);

  const refreshSessions = useCallback(() => {
    if (!currentChannelId) return;
    void fetchPlatformSessions(platform, { channelId: currentChannelId }, requestInit)
      .then((nextSessions) => {
        if (selection.current.currentAppId === currentAppId) setSessions(nextSessions);
      })
      .catch(() => undefined);
  }, [currentAppId, currentChannelId, platform, requestInit]);

  const handleForkSession = useCallback((id: string, draft: ForkDraft = { text: '' }) => {
    if (selection.current.currentAppId !== currentAppId) return;
    pendingForks.current.set(id, draft);
    setDraftTitles(current => ({ ...current, [id]: sessionTitleFromUserContent(draft.text) }));
    refreshSessions();
    // A background response must not take focus from another conversation.
    if (selection.current.sessionId === sessionId) handleSelectSession(id);
  }, [currentAppId, handleSelectSession, refreshSessions, sessionId]);

  const handleChatStateChange = useCallback(
    (id: string, from: ChatState, state: ChatState) => {
      if (shouldRefreshPlatformSessions(from, state)) {
        refreshSessions();
      }
      if (id === sessionId) onStateChange?.(state);
    },
    [onStateChange, refreshSessions, sessionId]
  );

  const handleMessageReceived = useCallback(
    (id: string, message: Message) => {
      if (
        message.sender === 'user' &&
        !isPersistedPlatformSession(id, sessions)
      ) {
        setDraftTitles(current => ({ ...current, [id]: sessionTitleFromUserContent(message.content) }));
      }
      chatProps.onMessageReceived?.(message);
    },
    [chatProps, sessions]
  );

  const handleToggleSessions = useCallback(() => {
    setConfirmingDeleteId(null);
    setFilePanelOpen(false);
    setHistoryOpen((open) => !open);
  }, []);

  const handleToggleFiles = useCallback(() => {
    setConfirmingDeleteId(null);
    setHistoryOpen(false);
    setFilePanelOpen((open) => !open);
  }, []);

  const handleToggleFullscreen = useCallback(() => {
    setIsFullscreen((open) => !open);
  }, []);

  const handleClose = useCallback(() => {
    setCollapsed(true);
    setIsFullscreen(false);
    setAppMenuOpen(false);
    onClose?.();
  }, [onClose]);

  const handleOpen = useCallback(() => {
    setHasOpened(true);
    setCollapsed(false);
    void reloadApps({ showLoading: false });
  }, [reloadApps]);

  useEffect(() => {
    if (collapsed || !(isFullscreen || appMenuOpen || historyOpen || filePanelOpen)) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return;
      const panel = menuRef.current?.parentElement;
      if (!panel || (!event.composedPath().includes(panel) && document.activeElement !== document.body)) return;
      event.preventDefault();
      if (appMenuOpen) setAppMenuOpen(false);
      else if (confirmingDeleteId) setConfirmingDeleteId(null);
      else if (historyOpen) setHistoryOpen(false);
      else if (filePanelOpen) setFilePanelOpen(false);
      else setIsFullscreen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [collapsed, isFullscreen, appMenuOpen, confirmingDeleteId, historyOpen, filePanelOpen]);

  const showLauncher = shouldShowPlatformLauncher({
    appCount: apps.length,
    canManageAgents,
  });
  const emptyApps = !loading && apps.length === 0;

  useEffect(() => {
    setChatWidth((current) => clampPlatformDockChatWidth(current, window.innerWidth, sideOpen));
  }, [sideOpen]);

  useEffect(() => {
    const onResize = () => {
      setViewportWidth(window.innerWidth);
      setChatWidth((current) =>
        clampPlatformDockChatWidth(current, window.innerWidth, historyOpenRef.current)
      );
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  useEffect(() => () => resizeCleanupRef.current?.(), []);

  const onResizePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (isFullscreen || event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      resizeCleanupRef.current?.();
      const startX = event.clientX;
      const startWidth = chatWidthRef.current;
      resizingRef.current = true;
      setResizing(true);
      const previousCursor = document.body.style.cursor;
      document.body.style.cursor = 'col-resize';
      const move = (ev: PointerEvent) => {
        setChatWidth(
          nextPlatformDockChatWidth(startWidth, ev.clientX - startX, window.innerWidth, historyOpenRef.current)
        );
      };
      const cleanup = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', stop);
        window.removeEventListener('pointercancel', stop);
        document.body.style.cursor = previousCursor;
        resizingRef.current = false;
        resizeCleanupRef.current = null;
      };
      const stop = (ev: PointerEvent) => {
        cleanup();
        setResizing(false);
        const next = nextPlatformDockChatWidth(
          startWidth,
          ev.clientX - startX,
          window.innerWidth,
          historyOpenRef.current
        );
        setChatWidth(next);
        void savePlatformWebchatWidth(platform, next, requestInit).catch(() => undefined);
      };
      resizeCleanupRef.current = cleanup;
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', stop);
      window.addEventListener('pointercancel', stop);
    },
    [isFullscreen, platform, requestInit]
  );

  useEffect(() => {
    const width = platformDockInsetWidth({
      visible: showLauncher && !forbidden && hasOpened && !collapsed,
      fullscreen: isFullscreen,
      historyOpen: sideOpen,
      chatWidth,
      viewportWidth,
    });
    document.documentElement.style.setProperty(WEBCHAT_DOCK_INSET_VAR, `${width}px`);
    return () => {
      document.documentElement.style.setProperty(WEBCHAT_DOCK_INSET_VAR, '0px');
    };
  }, [showLauncher, forbidden, hasOpened, collapsed, isFullscreen, sideOpen, chatWidth, viewportWidth]);

  if (forbidden || !showLauncher) {
    return null;
  }

  const headerTitle = emptyApps
    ? t('chat.headerTitle', '会话')
    : currentApp?.name || t('chat.defaultAssistantName', '平台助手');
  const localDraftIds = new Set([
    ...Object.keys(draftTitles),
    ...(sessionId ? [sessionId] : []),
  ]);
  const listItems: PlatformSession[] = [
    ...Array.from(localDraftIds)
      .filter(id => isPlatformDraftSession(id, sessions) || (id in draftTitles && !isPersistedPlatformSession(id, sessions)))
      .map(id => ({ id, title: draftTitles[id] || t('session.new', '新会话') })),
    ...sessions,
  ];

  return (
    <>
      {collapsed ? (
        <FabLauncher
          ref={!hasOpened ? ref : undefined}
          onOpen={handleOpen}
          storage={storage}
          storageKey={fabPositionStorageKey(storagePrefix, userId, teamId)}
        />
      ) : null}
      {hasOpened ? (
        <div
          ref={ref}
          className={
            isFullscreen
              ? 'fixed inset-0 z-[2000] flex h-full w-full flex-col overflow-hidden font-sans'
              : `fixed bottom-0 right-0 top-0 z-[1200] flex flex-col overflow-hidden font-sans${
                  resizing ? '' : ' transition-[width] duration-200 ease-out'
                }`
          }
          style={{
            width: isFullscreen
              ? undefined
              : chatWidth + (sideOpen ? dockRailWidth : 0),
            background: WC.white,
            borderLeft: isFullscreen ? undefined : `1px solid ${WC.dockEdge}`,
            display: collapsed ? 'none' : undefined,
          }}
          aria-hidden={collapsed}
        >
      {!isFullscreen ? (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={t('chat.resizeDock', '拖拽调整宽度')}
          aria-valuemin={PLATFORM_DOCK_CHAT_MIN_WIDTH}
          aria-valuenow={chatWidth}
          title={t('chat.resizeDock', '拖拽调整宽度')}
          className="absolute bottom-0 left-0 top-0 z-30 w-3 cursor-col-resize touch-none"
          onPointerDown={onResizePointerDown}
        />
      ) : null}
      <div ref={menuRef} className="relative flex-shrink-0">
        <div
          className="flex h-12 items-center gap-1.5 pl-4 pr-2"
          style={{
            background: WC.headerBg,
            color: WC.headerInk,
            borderBottom: `1px solid ${WC.botBorder}`,
          }}
        >
          {emptyApps ? (
            <div className="min-w-0 flex-1 truncate text-sm font-medium">{t('chat.headerTitle', '会话')}</div>
          ) : (
            <button
              type="button"
              title={t('chat.switchAgent', '切换智能体')}
              onClick={() => setAppMenuOpen((open) => !open)}
              className="flex min-w-0 flex-1 items-center gap-1 border-none bg-transparent p-0 text-left text-sm font-medium"
              style={{ color: WC.headerInk }}
            >
              <span className="truncate">{headerTitle}</span>
              <svg
                width="12"
                height="12"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                className="flex-shrink-0"
                style={{ color: WC.muted }}
              >
                <path d={appMenuOpen ? 'M18 15l-6-6-6 6' : 'M6 9l6 6 6-6'} />
              </svg>
            </button>
          )}
          {!emptyApps && (
            <>
              <QuietIcon title={t('chat.newConversation', '新对话')} onClick={handleNewChat}>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M12 5v14M5 12h14" />
                </svg>
              </QuietIcon>
              <QuietIcon
                title={filePanelOpen ? t('chat.collapseFiles', '收起文件') : t('chat.generatedFiles', '已生成文件')}
                onClick={handleToggleFiles}
                active={filePanelOpen}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" />
                </svg>
              </QuietIcon>
              <QuietIcon
                title={historyOpen ? t('chat.collapseHistory', '收起历史') : t('chat.historySessions', '历史会话')}
                onClick={handleToggleSessions}
                active={historyOpen}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M3 12a9 9 0 1 0 3-6.7" />
                  <path d="M3 4v5h5" />
                  <path d="M12 7v5l3 2" />
                </svg>
              </QuietIcon>
            </>
          )}
          {showFullscreenButton && !emptyApps && (
            <QuietIcon
              title={isFullscreen ? t('chat.exitFullscreen', '退出全屏') : t('chat.fullscreen', '全屏')}
              onClick={handleToggleFullscreen}
              active={isFullscreen}
            >
              {isFullscreen ? (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3" />
                </svg>
              ) : (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3" />
                </svg>
              )}
            </QuietIcon>
          )}
          <QuietIcon title={t('chat.close', '关闭')} onClick={handleClose}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <path d="M15 4v16" />
            </svg>
          </QuietIcon>
        </div>
        {appMenuOpen && !emptyApps ? (
          <div
            className="absolute left-2 right-2 top-[54px] z-20 overflow-hidden rounded-lg"
            style={{ background: WC.white, border: `1px solid ${WC.botBorder}` }}
          >
            {apps.map((app) => {
              const active = app.id === currentApp?.id;
              return (
                <button
                  key={app.id}
                  type="button"
                  className="block w-full truncate px-3 py-2 text-left text-[13px]"
                  style={{
                    background: active ? WC.primaryBg : WC.white,
                    color: active ? WC.indigo : WC.botText,
                    fontWeight: active ? 600 : 400,
                    borderBottom: `1px solid ${WC.botBorder}`,
                  }}
                  onClick={() => handleSelectApp(app)}
                >
                  {app.name}
                </button>
              );
            })}
          </div>
        ) : null}
      </div>

      {emptyApps ? (
        <div
          className="flex flex-1 flex-col items-center justify-center px-7 text-center"
          style={{ background: WC.stage, color: WC.muted }}
        >
          <p className="text-sm font-medium" style={{ color: WC.botText }}>
            {t('agents.emptyTitle', '还没有可对话的智能体')}
          </p>
          <p className="mt-2 text-xs leading-[18px]">
            {t('agents.emptyHint', '请先发布智能体，并在详情中开通「平台」渠道。开通后即可在这里对话。')}
          </p>
          {manageAgentsUrl ? (
            <a
              href={manageAgentsUrl}
              className="mt-4 inline-flex h-8 cursor-pointer items-center justify-center rounded-md px-3 text-sm font-medium no-underline hover:opacity-90"
              style={{ background: WC.indigo, color: WC.onPrimary }}
            >
              {t('agents.manageCta', '前往智能体列表')}
            </a>
          ) : null}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-stretch overflow-hidden">
          {historyOpen ? (
            <HistoryRail
              items={listItems}
              sessionId={sessionId}
              loading={loading}
              wide={isFullscreen}
              dockWidth={dockRailWidth}
              onSelect={handleSelectSession}
              canDelete={(id) => !isPersistedPlatformSession(id, sessions) || Boolean(platform.deleteSessionUrl)}
              confirmingDeleteId={confirmingDeleteId}
              deletingId={deletingId}
              onRequestDelete={setConfirmingDeleteId}
              onConfirmDelete={(id) => void handleDeleteSession(id)}
              onCancelDelete={() => setConfirmingDeleteId(null)}
            />
          ) : filePanelOpen ? (
            <div
              className="flex min-h-0 flex-shrink-0 flex-col self-stretch overflow-hidden"
              style={{
                width: isFullscreen ? HISTORY_RAIL_FULL : dockRailWidth,
                background: WC.stage,
                borderRight: `1px solid ${WC.botBorder}`,
              }}
            >
              <SessionFileBar files={sessionFiles} />
            </div>
          ) : null}
          <div className="relative min-h-0 min-w-0 flex-1 self-stretch" style={{ background: WC.stage }}>
            {/* inset 给出确定高度。侧栏打开时 h-full 的百分比高度会失效，输入框就贴到顶部。 */}
            <div className="absolute inset-0 flex min-h-0 flex-col overflow-hidden">
            {currentApp && sessionId && chatUrl ? (
              <React.Suspense
                fallback={
                  <div className="flex-1 p-4">
                    <ConversationSkeleton />
                  </div>
                }
              >
                {mountedChats.filter(chat => chat.appId === currentApp.id).map(chat => (
                  <div key={`${chat.appId}:${chat.id}`} className={chat.id === sessionId ? 'flex min-h-0 flex-1 flex-col' : 'hidden'}>
                    <PlatformSessionChat
                      {...chatProps}
                      session={chat}
                      onForkSession={handleForkSession}
                      onAnswerFeedback={feedbackUrl
                        ? (messageId, feedback, detail) => saveAnswerFeedback(feedbackUrl, currentApp.channelId, chat.id, messageId, feedback, requestInit, detail)
                        : undefined}
                      kickoffMessage={chat.id === sessionId ? chatProps.kickoffMessage : undefined}
                      locale={props.locale}
                      sseUrl={chatUrl}
                      showHeader={false}
                      conversationHistoryEnabled={currentApp.enableConversationHistory !== false}
                      guide={currentApp.guide}
                      jobMgmtEnabled={currentApp.jobMgmtEnabled === true}
                      enableStorage={false}
                      apiKey={apiKey}
                      credentials={requestInit.credentials}
                      requestHeaders={requestInit.headers}
                      platform={platform}
                      runChannelId={currentApp.channelId}
                      historyLoading={false}
                      onSessionFilesChange={handleSessionFilesChange}
                      wideLayout={isFullscreen}
                      onSessionStateChange={handleChatStateChange}
                      onSessionMessageReceived={handleMessageReceived}
                      onClose={handleClose}
                      onStreamingStop={handleStreamingStop}
                      placeholder={t('chat.inputPlaceholder', '请输入消息...')}
                    />
                  </div>
                ))}
                {failedForkId === sessionId && !mountedChat && (
                  <button type="button" className="m-auto text-sm" onClick={() => setFailedForkId(undefined)}>
                    {t('session.retryLoad')}
                  </button>
                )}
                {messagesLoading && !mountedChat && failedForkId !== sessionId ? <div className="flex-1 p-4"><ConversationSkeleton /></div> : null}
              </React.Suspense>
            ) : (
              <div className="flex-1 p-4">
                <ConversationSkeleton />
              </div>
            )}
            </div>
          </div>
        </div>
      )}
        </div>
      ) : null}
    </>
  );
}));

PlatformChatInner.displayName = 'PlatformChat';

export const PlatformChat = React.forwardRef<HTMLDivElement, PlatformChatProps>((props, ref) => (
  <WebChatLocaleProvider locale={props.locale}>
    <PlatformChatInner {...props} ref={ref} />
  </WebChatLocaleProvider>
));

PlatformChat.displayName = 'PlatformChat';

export function shouldRenderPlatformChat(props: Pick<PlatformChatProps, 'platform' | 'sseUrl'>): boolean {
  return isPlatformMode(props);
}
