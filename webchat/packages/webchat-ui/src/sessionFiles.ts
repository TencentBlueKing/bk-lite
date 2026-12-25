import type { FileDelivery } from '@bk-lite/chat-content/ui';

const API_V1_PREFIX = '/api/v1/';
const API_PROXY_PREFIX = '/api/proxy/';

export type SessionAttachmentFile = {
  id: string;
  filename: string;
  fileUrl: string;
  ext: string;
  createdAt?: number;
  source?: string;
};

const hasUnsafeCharacters = (url: string) => Array.from(url).some((character) => {
  const codePoint = character.codePointAt(0) ?? 0;
  return codePoint <= 0x1F || codePoint === 0x7F || character === '\\';
});

const hasParentSegment = (url: string) => url.split(/[?#]/, 1)[0].split('/').some((part) => {
  try {
    return decodeURIComponent(part) === '..';
  } catch {
    return true;
  }
});

const currentPageOrigin = () => {
  if (typeof window === 'undefined' || !window.location) {
    return '';
  }
  return window.location.origin || '';
};

/** 只放行同源地址，或已知的 `/api/proxy/`（含 `/api/v1/` 改写）路径。 */
export function normalizeSafeDownloadUrl(url?: string, currentOrigin?: string): string {
  const trimmed = url?.trim() ?? '';
  if (!trimmed || hasUnsafeCharacters(trimmed) || trimmed.startsWith('//')) {
    return '';
  }

  const normalized = trimmed.startsWith(API_V1_PREFIX)
    ? `${API_PROXY_PREFIX}${trimmed.slice(API_V1_PREFIX.length)}`
    : trimmed;
  if (
    (normalized.startsWith(API_PROXY_PREFIX) || normalized === '/api/proxy')
    && !hasParentSegment(normalized)
  ) {
    return normalized;
  }

  const origin = (currentOrigin ?? currentPageOrigin()).trim();
  if (!origin || !/^(https?:\/\/|blob:)/i.test(normalized)) {
    return '';
  }

  try {
    const allowedOrigin = new URL(origin).origin;
    const parsed = new URL(normalized);
    if (parsed.username || parsed.password || parsed.origin !== allowedOrigin) {
      return '';
    }
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:' && parsed.protocol !== 'blob:') {
      return '';
    }
    return normalized;
  } catch {
    return '';
  }
}

/** 非白名单地址不创建链接、不导航。 */
export function openSafeDownload(
  file: Pick<SessionAttachmentFile, 'fileUrl' | 'filename'>,
  currentOrigin?: string,
): boolean {
  const safeUrl = normalizeSafeDownloadUrl(file.fileUrl, currentOrigin);
  if (!safeUrl || typeof document === 'undefined' || !document.body) {
    return false;
  }
  const link = document.createElement('a');
  link.setAttribute('href', safeUrl);
  link.setAttribute('download', file.filename);
  link.rel = 'noopener noreferrer';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  return true;
}

type ToolCallLike = {
  id?: string;
  name?: string;
  result?: string;
};

type ContentChunkLike = {
  type?: string;
  toolCalls?: ToolCallLike[];
};

type MessageLike = {
  id?: string;
  sender?: string;
  timestamp?: number;
  content?: string | Array<{ text?: string; message?: string } | string>;
  fileDelivery?: FileDelivery;
  metadata?: { contentChunks?: ContentChunkLike[]; reportFileDownloads?: Download[] } | null;
};

function messageText(message: MessageLike): string {
  const content = message.content;
  if (typeof content === 'string') {
    return content.trim();
  }
  if (!Array.isArray(content)) {
    return '';
  }
  return content
    .map((part) => (typeof part === 'string' ? part : part.text || part.message || ''))
    .join(' ')
    .trim();
}

type Download = {
  filename?: string;
  file_url?: string;
  download_id?: string;
  attachment_asset_id?: number;
  skipped?: boolean;
};

function parseAttachmentResult(result: string): Download | null {
  try {
    const parsed = JSON.parse(result) as Download;
    if (parsed && typeof parsed === 'object') {
      return parsed;
    }
  } catch {
    const filename = result.match(/["']filename["']\s*:\s*["']([^"']+)["']/)?.[1];
    const fileUrl = result.match(/["']file_url["']\s*:\s*["']([^"']+)["']/)?.[1];
    if (filename || fileUrl) {
      return { filename, file_url: fileUrl };
    }
  }
  return null;
}

export function fileExtension(filename: string): string {
  const dot = filename.lastIndexOf('.');
  if (dot <= 0 || dot === filename.length - 1) {
    return '';
  }
  return filename.slice(dot + 1).toLowerCase();
}

export function collectSessionAttachmentFiles(messages: MessageLike[]): SessionAttachmentFile[] {
  const files = new Map<string, SessionAttachmentFile>();
  let source = '';
  for (const message of messages) {
    if (message.sender === 'user') {
      source = messageText(message) || source;
      continue;
    }
    const add = (file: Download | null, id?: string) => {
      if (file?.skipped || typeof file?.filename !== 'string' || typeof file.file_url !== 'string') return;
      const fileUrl = normalizeSafeDownloadUrl(file.file_url);
      if (!fileUrl || !file.filename) return;
      const key = file.attachment_asset_id ? 'asset-' + file.attachment_asset_id : fileUrl;
      files.set(key, {
        id: file.attachment_asset_id ? key : id || file.download_id || fileUrl,
        filename: file.filename, fileUrl, ext: fileExtension(file.filename),
        createdAt: message.timestamp, source: source || undefined,
      });
    };
    // Run state supersedes old event URLs, including after expiry or a failed retry.
    if (message.fileDelivery) {
      if (message.fileDelivery.status === 'ready') add(message.fileDelivery);
      continue;
    }
    const reports = message.metadata?.reportFileDownloads;
    if (Array.isArray(reports)) reports.forEach(file => add(file));
    const chunks = message.metadata?.contentChunks;
    if (!Array.isArray(chunks)) continue;
    for (const chunk of chunks) {
      if (chunk?.type !== 'toolCalls' || !Array.isArray(chunk.toolCalls)) continue;
      for (const tool of chunk.toolCalls) {
        if (tool?.name !== 'generate_attachment_file' || !tool.result) continue;
        add(parseAttachmentResult(tool.result), tool.id);
      }
    }
  }
  // A legacy report event can carry the same URL as a tool result without an asset id.
  const byUrl = new Map(Array.from(files.values(), file => [file.fileUrl, file]));
  return Array.from(byUrl.values());
}
