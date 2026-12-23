/** 工具结果是否应展示为失败（凭据/配置/JSON error 等）。 */

const AUTH_OR_CONFIG_FAILURE =
  /无法加载\s*kubernetes|请检查 kubeconfig|unauthorized|\b401\b|\b403\b|invalid[_\s-]?credentials|permission denied|AttributeError|TypeError|decrypt failed|解密失败/i;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const parseRecord = (text: string): Record<string, unknown> | null => {
  if (!text.startsWith('{')) return null;
  try {
    const parsed: unknown = JSON.parse(text);
    return isRecord(parsed) ? parsed : null;
  } catch {
    return null;
  }
};

const isRetrievedToolText = (text: string): boolean => {
  const first = text.split('\n', 1)[0] || '';
  return /^\d+(?:\.\d+)?\t/.test(first) || /^(?:\/|[A-Za-z]:[\\/]).*:/.test(first);
};

const envelopeStatus = (payload: Record<string, unknown>): number | null => {
  const data = payload.data;
  const raw = isRecord(data) && 'status' in data ? data.status : payload.status;
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : null;
};

const hasErrorValue = (value: unknown): boolean => {
  if (value == null || value === '' || value === false) return false;
  if (Array.isArray(value)) return value.length > 0;
  if (isRecord(value)) return Object.keys(value).length > 0;
  return true;
};

export const isToolResultErrorContent = (content: string): boolean => {
  const text = String(content || '').trim();
  if (!text) return false;
  if (/^Python 执行失败（退出码 -?\d+）[：:]/.test(text)) return true;

  // 成功回执的正文可以包含 401、403 或 error 字样。只看回执本身的成功标记和 HTTP 状态。
  const payload = parseRecord(text);
  if (payload) {
    if (payload.success === false || hasErrorValue(payload.error)) return true;
    const status = envelopeStatus(payload);
    if (status === 401 || status === 403) return true;
    if (payload.success === true) return false;
  }

  if (isRetrievedToolText(text)) return false;

  if (/"error"\s*:/.test(text)) return true;
  if (AUTH_OR_CONFIG_FAILURE.test(text)) return true;
  if (/^error[:\s]/i.test(text) || /^exception[:\s]/i.test(text)) return true;
  return false;
};
