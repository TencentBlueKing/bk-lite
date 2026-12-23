import { applyAnsweredUserChoices } from '@bk-lite/chat-content/userChoiceOptions';
import { answerFeedbackReasons } from './types';
import type { FeedbackTag, AnswerFeedbackDetail, ChatState, Message, PlatformContract, WebChatConfig } from './types';
import {
  assembleAguiHistoryParts,
  assembleAguiHistoryText,
  type HistoryContentChunk,
} from './aguiHistoryText';
import { translate, type Translate } from './i18n';

const TEMPLATE_TOKEN = /\{(\w+)\}/g;

export interface PlatformApplication {
  id: string;
  /** 列表展示名：渠道名；跨智能体重名时会带上智能体名 */
  name: string;
  /** SkillChannel binding id used by platform/web chat APIs. */
  channelId: string;
  skillId?: string;
  /** 所属智能体名称，用于跨智能体同名渠道消歧 */
  skillName?: string;
  guide?: string;
  enableConversationHistory?: boolean;
  /** 当前智能体启用了作业管理，对话里才出现分发文件入口。 */
  jobMgmtEnabled?: boolean;
}

export interface PlatformSession {
  id: string;
  title: string;
  source?: string;
  updatedAt?: string;
}

export interface PlatformSelection {
  appId: string;
  sessionId: string;
}

export class PlatformAccessDeniedError extends Error {
  readonly status = 403;

  constructor(message = 'Platform chat applications are not accessible') {
    super(message);
    this.name = 'PlatformAccessDeniedError';
  }
}

export function isPlatformMode(
  config: Pick<WebChatConfig, 'platform' | 'sseUrl'> | null | undefined
): boolean {
  const platform = config?.platform;
  if (!platform) {
    return false;
  }
  return Boolean(
    platform.applicationsUrl &&
      platform.sessionsUrl &&
      platform.messagesUrl &&
      platform.chatUrlTemplate
  );
}

export function fillUrlTemplate(
  template: string,
  vars: Record<string, string | number | undefined | null>
): string {
  return template.replace(TEMPLATE_TOKEN, (_, key: string) => {
    const value = vars[key];
    return value === undefined || value === null ? '' : encodeURIComponent(String(value));
  });
}

export function unwrapPlatformPayload(body: unknown): unknown {
  if (body && typeof body === 'object' && 'result' in body && 'data' in body) {
    return (body as { data: unknown }).data;
  }
  return body;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

export function asRecordList(payload: unknown): Record<string, unknown>[] {
  if (Array.isArray(payload)) {
    return payload.filter(isRecord);
  }
  if (isRecord(payload)) {
    for (const key of ['results', 'items', 'data', 'messages'] as const) {
      const nested = payload[key];
      if (Array.isArray(nested)) {
        return nested.filter(isRecord);
      }
    }
  }
  return [];
}

export function mapPlatformApplications(
  rows: Record<string, unknown>[],
  t: Translate = translate,
): PlatformApplication[] {
  const prepared = rows
    .map((item) => {
      const id = String(item.id ?? item.channel_id ?? '');
      const channelId = String(item.channel_id ?? item.id ?? '');
      const channelName =
        String(item.name ?? item.app_name ?? '').trim() ||
        String(item.skill_name ?? '').trim() ||
        (id ? t('session.channelFallback', '渠道 {id}', { id }) : '');
      const skillName = String(item.skill_name ?? '').trim() || undefined;
      const skillId =
        item.skill_id === undefined || item.skill_id === null ? undefined : String(item.skill_id);
      const jobMgmtEnabled = item.job_mgmt_enabled === true;
      return {
        id,
        channelName,
        channelId,
        skillId,
        skillName,
        guide: typeof item.guide === 'string' ? item.guide.trim() : '',
        enableConversationHistory: item.enable_conversation_history !== false,
        ...(jobMgmtEnabled ? { jobMgmtEnabled: true } : {}),
      };
    })
    .filter((item) => item.id && item.channelId);

  const channelNameCounts = new Map<string, number>();
  for (const item of prepared) {
    channelNameCounts.set(item.channelName, (channelNameCounts.get(item.channelName) || 0) + 1);
  }

  const withDisplay = prepared.map((item) => {
    const collision = (channelNameCounts.get(item.channelName) || 0) > 1;
    // 渠道名与智能体名不同，或列表内渠道名撞车时，展示「渠道名（智能体名）」
    const name =
      item.skillName && (collision || item.skillName !== item.channelName)
        ? `${item.channelName}（${item.skillName}）`
        : item.channelName;
    return {
      id: item.id,
      name,
      channelId: item.channelId,
      skillId: item.skillId,
      skillName: item.skillName,
      ...(item.guide ? { guide: item.guide } : {}),
      enableConversationHistory: item.enableConversationHistory,
      ...(item.jobMgmtEnabled ? { jobMgmtEnabled: true } : {}),
    };
  });

  const displayCounts = new Map<string, number>();
  for (const app of withDisplay) {
    displayCounts.set(app.name, (displayCounts.get(app.name) || 0) + 1);
  }

  // 智能体名也相同导致展示仍撞车时，追加 skillId
  return withDisplay.map((app) => {
    if ((displayCounts.get(app.name) || 0) <= 1 || !app.skillId) {
      return app;
    }
    return { ...app, name: `${app.name}#${app.skillId}` };
  });
}

function optionalTime(value: unknown): string | undefined {
  if (typeof value === 'string' && value.trim()) {
    return value;
  }
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return value.toISOString();
  }
  return undefined;
}

export function mapPlatformSessions(
  rows: Record<string, unknown>[],
  t: Translate = translate,
): PlatformSession[] {
  return rows
    .map((item) => ({
      id: String(item.session_id ?? item.id ?? ''),
      title: String(item.title ?? t('session.new', '新会话')),
      source: typeof item.source === 'string' ? item.source : undefined,
      updatedAt: optionalTime(item.updated_at ?? item.created_at ?? item.first_time),
    }))
    .filter((item) => item.id);
}

export function formatSessionTime(
  value?: string,
  now = Date.now(),
  t: Translate = translate,
): string | undefined {
  if (!value) {
    return undefined;
  }
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return undefined;
  }
  const delta = Math.max(0, now - timestamp);
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (delta < minute) return t('session.justNow', '刚刚');
  if (delta < hour) {
    return t('session.minutesAgo', '{count} 分钟前', { count: Math.floor(delta / minute) });
  }
  if (delta < day) {
    return t('session.hoursAgo', '{count} 小时前', { count: Math.floor(delta / hour) });
  }
  if (delta < 2 * day) return t('session.yesterday', '昨天');
  if (delta < 30 * day) {
    return t('session.daysAgo', '{count} 天前', { count: Math.floor(delta / day) });
  }
  return t('session.monthsAgo', '{count} 个月前', {
    count: Math.max(1, Math.floor(delta / (30 * day))),
  });
}

function extractMessageText(content: unknown): string {
  const assembled = assembleAguiHistoryText(content);
  if (assembled !== null) {
    return assembled;
  }
  if (typeof content === 'string') {
    return content;
  }
  if (Array.isArray(content)) {
    return content
      .map((part) => {
        if (typeof part === 'string') return part;
        if (isRecord(part) && typeof part.text === 'string') return part.text;
        if (isRecord(part) && typeof part.content === 'string') return part.content;
        if (isRecord(part) && typeof part.delta === 'string') return part.delta;
        return '';
      })
      .filter(Boolean)
      .join('\n');
  }
  if (isRecord(content)) {
    if (typeof content.content === 'string') return content.content;
    if (typeof content.text === 'string') return content.text;
    if (typeof content.message === 'string') return content.message;
    if (typeof content.delta === 'string') return content.delta;
  }
  return content == null ? '' : String(content);
}

function hasToolCallChunks(chunks: HistoryContentChunk[] | undefined): boolean {
  return Boolean(
    chunks?.some((chunk) => chunk.type === 'toolCalls' && chunk.toolCalls.length > 0)
  );
}

export function mapPlatformMessages(rows: Record<string, unknown>[]): Message[] {
  const messages = rows
    .map((item, index) => {
      const role: Message['sender'] =
        item.conversation_role === 'user' || item.role === 'user' ? 'user' : 'bot';
      const timeValue = item.conversation_time ?? item.created_at ?? item.timestamp;
      const timestamp =
        typeof timeValue === 'number'
          ? timeValue
          : Date.parse(String(timeValue ?? '')) || Date.now() + index;
      const rawContent = item.conversation_content ?? item.content;
      const parts = assembleAguiHistoryParts(rawContent);
      const text = parts ? parts.text : extractMessageText(rawContent);
      const thinking = parts?.thinking?.trim() || '';
      const contentChunks = parts?.contentChunks.some(chunk => chunk.type !== 'text' || chunk.activity)
        ? parts?.contentChunks
        : undefined;
      const attachments = historyAttachments(item.attachments);
      const metadata = {
        ...(parts?.structured || {}),
        ...(role === 'user' && item.can_replay === false ? { canReplay: false } : {}),
        ...(parts?.plannedSteps.length ? { plannedSteps: parts.plannedSteps } : {}),
        ...(thinking ? { thinking, isThinking: false } : {}),
        ...(contentChunks ? { contentChunks } : {}),
        ...(attachments.length > 0 ? { attachments } : {}),
      };
      const rating: Pick<Message, 'persistedMessageId' | 'feedback'> =
        item.conversation_role === 'assistant' && typeof item.id === 'number' &&
        (item.feedback === null || item.feedback === 'like' || item.feedback === 'dislike')
          ? { persistedMessageId: item.id, feedback: item.feedback }
          : {};
      const detail = item.feedback_detail;
      let feedbackDetail: AnswerFeedbackDetail | undefined;
      if (rating.feedback && isRecord(detail) && typeof detail.comment === 'string') {
        const stored = Array.isArray(detail.reasons) ? detail.reasons : [detail.reason];
        const allowed: readonly FeedbackTag[] = rating.feedback === 'like' ? answerFeedbackReasons.like
          : [...answerFeedbackReasons.dislike, 'incomplete', 'hard_to_use'];
        feedbackDetail = { reasons: allowed.filter(tag => stored.includes(tag)), comment: detail.comment };
      }
      return {
        ...(feedbackDetail ? { feedbackDetail } : {}),
        id: String(item.id ?? `history_${index}`),
        ...rating,
        type: 'text' as const,
        content: text,
        sender: role,
        timestamp,
        ...(Object.keys(metadata).length > 0 ? { metadata } : {}),
      };
    })
    .filter(
      (item) =>
        String(item.content).trim() !== '' ||
        Object.values(item.metadata || {}).some(value => Array.isArray(value) && value.length > 0) ||
        Boolean(item.metadata?.thinking) ||
        Boolean(item.metadata?.jobTaskOutcome) ||
        hasToolCallChunks(item.metadata?.contentChunks as HistoryContentChunk[] | undefined) ||
        (Array.isArray(item.metadata?.attachments) && item.metadata.attachments.length > 0)
    );
  const answered = applyAnsweredUserChoices(messages.map(item => ({
    role: item.sender, content: item.content, userChoiceRequests: item.metadata?.userChoiceRequests,
  })));
  return messages.map((item, index) => answered[index].userChoiceRequests?.length
    ? { ...item, metadata: { ...item.metadata, userChoiceRequests: answered[index].userChoiceRequests } }
    : item);

}

function historyAttachments(value: unknown): Array<Record<string, unknown>> {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is Record<string, unknown> => {
    if (!isRecord(item)) return false;
    const id = Number(item.id);
    return Number.isFinite(id) && id > 0 && typeof item.name === 'string';
  });
}

export function lastSessionStorageKey(prefix: string, userId: string, teamId: string): string {
  return `${prefix}:${userId}:${teamId}`;
}

export function dockCollapsedStorageKey(prefix: string, userId: string, teamId: string): string {
  return `${prefix}:collapsed:${userId}:${teamId}`;
}

/** Missing key or unreadable storage means collapsed (open when needed).
 * PlatformChat keeps dock chrome in memory; these helpers remain for hosts
 * that still want optional persistence. */
export function readDockCollapsed(
  storage: Pick<Storage, 'getItem'> | null | undefined,
  key: string
): boolean {
  if (!storage) {
    return true;
  }
  try {
    return storage.getItem(key) !== '0';
  } catch {
    return true;
  }
}

export function writeDockCollapsed(
  storage: Pick<Storage, 'setItem'> | null | undefined,
  key: string,
  collapsed: boolean
): void {
  if (!storage) {
    return;
  }
  try {
    storage.setItem(key, collapsed ? '1' : '0');
  } catch {
    // Ignore quota / private-mode failures.
  }
}

export function readLastSelection(
  storage: Pick<Storage, 'getItem'> | null | undefined,
  key: string
): PlatformSelection | null {
  if (!storage) {
    return null;
  }
  try {
    const raw = storage.getItem(key);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as PlatformSelection;
    if (!parsed?.appId || !parsed?.sessionId) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function writeLastSelection(
  storage: Pick<Storage, 'setItem'> | null | undefined,
  key: string,
  selection: PlatformSelection
): void {
  if (!storage) {
    return;
  }
  try {
    storage.setItem(key, JSON.stringify(selection));
  } catch {
    // Ignore quota / private-mode failures; chat still works without restore.
  }
}

export function resolvePlatformSelection(
  apps: PlatformApplication[],
  sessions: PlatformSession[],
  stored: PlatformSelection | null
): { app: PlatformApplication | null; sessionId: string | null } {
  if (apps.length === 0) {
    return { app: null, sessionId: null };
  }
  const app = apps.find((item) => item.id === stored?.appId) ?? apps[0];
  const restoreStoredSession =
    stored?.appId === app.id && sessions.some((item) => item.id === stored.sessionId);
  const sessionId = restoreStoredSession ? stored!.sessionId : sessions[0]?.id ?? null;
  return { app, sessionId };
}

/**
 * After a published-app refetch: keep the current app if it is still listed
 * (using the fresh row so names stay current). Otherwise fall back to the
 * stored selection or the first remaining app.
 */
export function mergePlatformCurrentApp(
  nextApps: PlatformApplication[],
  currentApp: PlatformApplication | null,
  stored: PlatformSelection | null
): PlatformApplication | null {
  if (currentApp) {
    const stillThere = nextApps.find((app) => app.id === currentApp.id);
    if (stillThere) {
      return stillThere;
    }
  }
  return resolvePlatformSelection(nextApps, [], stored).app;
}

export function createPlatformSessionId(): string {
  return `session_${Date.now()}`;
}

export function isPlatformDraftSession(
  sessionId: string | null | undefined,
  sessions: Array<{ id: string }>
): boolean {
  return Boolean(
    sessionId?.startsWith('session_') && !sessions.some((item) => item.id === sessionId)
  );
}

export function shouldFetchPlatformMessages(input: {
  sessionId: string | null;
  loadedSessionId: string | null;
  sessions: Array<{ id: string }>;
}): boolean {
  if (!input.sessionId) {
    return false;
  }
  if (isPlatformDraftSession(input.sessionId, input.sessions)) {
    return false;
  }
  return input.loadedSessionId !== input.sessionId;
}

export function isPersistedPlatformSession(
  sessionId: string | null | undefined,
  sessions: PlatformSession[]
): boolean {
  return Boolean(sessionId && sessions.some((item) => item.id === sessionId));
}

export function sessionTitleFromUserContent(
  content: Message['content'],
  max = 50,
  t: Translate = translate,
): string {
  let text = '';
  if (typeof content === 'string') {
    text = content;
  } else if (Array.isArray(content)) {
    text = content
      .map((part) => (typeof part.message === 'string' ? part.message : part.text) || '')
      .join('');
  }
  text = text.trim().replace(/\s+/g, ' ');
  if (!text) return t('session.new', '新会话');
  return text.length > max ? `${text.slice(0, max)}...` : text;
}

/** 发完一轮后才拉历史：握手阶段的 connected 不刷新，避免会话还没落库。 */
export function shouldRefreshPlatformSessions(from: ChatState, to: ChatState): boolean {
  return to === 'idle' || (from === 'chatting' && to === 'connected');
}

/** Drop a session from the list. If it was current, `currentId` becomes null. */
export function removePlatformSession(
  sessions: PlatformSession[],
  deletedId: string,
  currentId: string | null
): { sessions: PlatformSession[]; currentId: string | null } {
  return {
    sessions: sessions.filter((item) => item.id !== deletedId),
    currentId: currentId === deletedId ? null : currentId,
  };
}

export function isRequiredPlatformContract(
  platform: PlatformContract | undefined
): platform is PlatformContract {
  return isPlatformMode({ platform });
}

/**
 * Host fires this after publish / disable / platform-channel changes so the
 * dock can refetch without a full page reload. Keep the string in sync with
 * `web/src/app/(core)/components/global-webchat/apps-changed.ts`.
 */
export const WEBCHAT_APPS_CHANGED_EVENT = 'bk-webchat:apps-changed';

/** Host shell reads this to inset page content while the dock is open. */
export const WEBCHAT_DOCK_INSET_VAR = '--bk-webchat-dock-width';
export const PLATFORM_DOCK_CHAT_WIDTH = 380;
export const PLATFORM_DOCK_CHAT_MIN_WIDTH = 320;
/** 侧边栏（含历史轨）最多占视口宽度的一半。 */
export const PLATFORM_DOCK_MAX_VIEWPORT_RATIO = 0.5;
/** 历史和已生成文件共用这一栏，切换时窗口宽度不变。 */
export const PLATFORM_HISTORY_RAIL_DOCK = 280;

function platformDockHalf(viewportWidth?: number): number {
  return typeof viewportWidth === 'number' && Number.isFinite(viewportWidth)
    ? Math.round(viewportWidth * PLATFORM_DOCK_MAX_VIEWPORT_RATIO)
    : Number.POSITIVE_INFINITY;
}

/**
 * Dock 侧栏宽度。半屏预算小于默认轨宽时跟着收缩，
 * 保证 chat + rail 不超过 PLATFORM_DOCK_MAX_VIEWPORT_RATIO。
 */
export function platformHistoryRailDockWidth(viewportWidth?: number): number {
  const half = platformDockHalf(viewportWidth);
  if (!Number.isFinite(half)) {
    return PLATFORM_HISTORY_RAIL_DOCK;
  }
  return Math.max(0, Math.min(PLATFORM_HISTORY_RAIL_DOCK, half));
}

/** 对话栏宽度。历史轨只在展开时计入这 50% 上限。 */
export function clampPlatformDockChatWidth(
  width: number,
  viewportWidth?: number,
  historyOpen = false
): number {
  const half = platformDockHalf(viewportWidth);
  const rail = historyOpen ? platformHistoryRailDockWidth(viewportWidth) : 0;
  const chatMax = Number.isFinite(half) ? half - rail : Number.POSITIVE_INFINITY;
  // 侧栏展开时遵守 chat + rail ≤ half；轨宽变大后可能低于 PLATFORM_DOCK_CHAT_MIN_WIDTH。
  const max =
    historyOpen && Number.isFinite(half)
      ? Math.max(0, chatMax)
      : Number.isFinite(half)
        ? Math.min(Math.max(PLATFORM_DOCK_CHAT_MIN_WIDTH, chatMax), half)
        : Number.POSITIVE_INFINITY;
  const min =
    historyOpen && Number.isFinite(half)
      ? Math.min(PLATFORM_DOCK_CHAT_MIN_WIDTH, max)
      : PLATFORM_DOCK_CHAT_MIN_WIDTH;
  if (!Number.isFinite(width)) {
    return Math.min(max, Math.max(min, PLATFORM_DOCK_CHAT_WIDTH));
  }
  return Math.round(Math.min(max, Math.max(min, width)));
}

/** 右缘固定，向左拖增大宽度。deltaX 为指针相对起点的水平位移。 */
export function nextPlatformDockChatWidth(
  startWidth: number,
  deltaX: number,
  viewportWidth?: number,
  historyOpen = false
): number {
  return clampPlatformDockChatWidth(startWidth - deltaX, viewportWidth, historyOpen);
}

export function readPlatformWebchatWidth(body: unknown): number {
  if (!body || typeof body !== 'object' || !('webchat_width' in body)) {
    return PLATFORM_DOCK_CHAT_WIDTH;
  }
  const raw = (body as { webchat_width: unknown }).webchat_width;
  const width = typeof raw === 'number' ? raw : Number(raw);
  return clampPlatformDockChatWidth(width);
}

/** 保存宽度的地址。宿主没单独传时，挂在已有的平台列表地址后面。 */
export function resolvePlatformWebchatWidthUrl(contract: {
  webchatWidthUrl?: string;
  applicationsUrl?: string;
}): string {
  const explicit = (contract.webchatWidthUrl || '').trim();
  if (explicit) {
    return explicit;
  }
  const applicationsUrl = (contract.applicationsUrl || '').trim();
  if (!applicationsUrl) {
    return '';
  }
  return applicationsUrl.endsWith('/') ? `${applicationsUrl}width/` : `${applicationsUrl}/width/`;
}

/**
 * Empty published-app list: hide the launcher unless the host says this user
 * can publish/enable agents (`canManageAgents: true`). `undefined` keeps the
 * legacy empty-state launcher for embeds that do not pass the flag.
 */
export function shouldShowPlatformLauncher(input: {
  appCount: number;
  canManageAgents?: boolean;
}): boolean {
  return input.appCount > 0 || input.canManageAgents !== false;
}

/** Width the host should reserve. Fullscreen covers the page, so inset is 0. */
export function platformDockInsetWidth(input: {
  visible: boolean;
  fullscreen?: boolean;
  historyOpen?: boolean;
  chatWidth?: number;
  viewportWidth?: number;
}): number {
  if (!input.visible || input.fullscreen) {
    return 0;
  }
  const chatWidth = clampPlatformDockChatWidth(
    input.chatWidth ?? PLATFORM_DOCK_CHAT_WIDTH,
    input.viewportWidth,
    Boolean(input.historyOpen)
  );
  const rail = input.historyOpen ? platformHistoryRailDockWidth(input.viewportWidth) : 0;
  return chatWidth + rail;
}

export const FAB_SIZE = 72;
export const FAB_MARGIN = 8;
export const FAB_DRAG_THRESHOLD = 6;
export const DEFAULT_FAB_POSITION: FabPosition = { right: 12, bottom: 16 };

export interface FabPosition {
  right: number;
  bottom: number;
}

export function fabPositionStorageKey(prefix: string, userId: string, teamId: string): string {
  return `${prefix}:fab:${userId}:${teamId}`;
}

export function shouldTreatAsFabDrag(
  dx: number,
  dy: number,
  threshold = FAB_DRAG_THRESHOLD
): boolean {
  return dx * dx + dy * dy >= threshold * threshold;
}

export function clampFabPosition(
  position: FabPosition,
  viewport: { width: number; height: number },
  size = FAB_SIZE,
  margin = FAB_MARGIN
): FabPosition {
  const maxRight = Math.max(margin, viewport.width - size - margin);
  const maxBottom = Math.max(margin, viewport.height - size - margin);
  return {
    right: Math.min(maxRight, Math.max(margin, position.right)),
    bottom: Math.min(maxBottom, Math.max(margin, position.bottom)),
  };
}

export function moveFabPosition(
  start: FabPosition,
  delta: { dx: number; dy: number },
  viewport: { width: number; height: number }
): FabPosition {
  return clampFabPosition(
    {
      right: start.right - delta.dx,
      bottom: start.bottom - delta.dy,
    },
    viewport
  );
}

export function readFabPosition(
  storage: Pick<Storage, 'getItem'> | null | undefined,
  key: string
): FabPosition | null {
  if (!storage) {
    return null;
  }
  try {
    const raw = storage.getItem(key);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as { right?: unknown; bottom?: unknown };
    if (typeof parsed.right !== 'number' || typeof parsed.bottom !== 'number') {
      return null;
    }
    if (!Number.isFinite(parsed.right) || !Number.isFinite(parsed.bottom)) {
      return null;
    }
    return { right: parsed.right, bottom: parsed.bottom };
  } catch {
    return null;
  }
}

export function writeFabPosition(
  storage: Pick<Storage, 'setItem'> | null | undefined,
  key: string,
  position: FabPosition
): void {
  if (!storage) {
    return;
  }
  try {
    storage.setItem(key, JSON.stringify(position));
  } catch {
    // Ignore quota / private-mode failures.
  }
}
