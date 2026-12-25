export interface OpenApiMetadata {
  method: string;
  path: string;
  summary: string;
}

export interface OpenApiCallTool {
  openapi?: OpenApiMetadata;
  name?: string;
  args?: string;
  result?: string;
}

function parseJson(value?: string): unknown {
  if (!value) return undefined;
  try { return JSON.parse(value); } catch { return undefined; }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function normalizeMethod(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const method = value.trim().toUpperCase();
  return /^(GET|POST|PUT|PATCH|DELETE|HEAD)$/.test(method) ? method : undefined;
}

function normalizePath(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const path = value.trim().split(/[?#]/, 1)[0].replace(/^\/(?!\/)/, '').replace(/^openapi\/v1\//, '');
  return path.length <= 128 && /^[a-zA-Z0-9_-]+(?:\/[a-zA-Z0-9_-]+)*\/?$/.test(path) ? path : undefined;
}

function catalogKey(method: string, path: string) {
  return `${method} ${path}`;
}

export function parseOpenApiMetadata(value: unknown): OpenApiMetadata | undefined {
  if (!isRecord(value) || typeof value.summary !== 'string') return undefined;
  const method = normalizeMethod(value.method);
  const path = normalizePath(value.path);
  const summary = value.summary.trim();
  return method && path && summary ? { method, path, summary } : undefined;
}

function readCall(tool: OpenApiCallTool) {
  const args = parseJson(tool.args);
  if (!isRecord(args)) return {};
  return { method: normalizeMethod(args.method), path: normalizePath(args.path) };
}

export function catalogSummaries(tools: readonly OpenApiCallTool[]) {
  const summaries = new Map<string, string>();
  for (const tool of tools) {
    if (tool.name !== 'openapi_http') continue;
    const { method, path } = readCall(tool);
    if (method !== 'GET' || path !== 'system-mgmt/openapi-catalog') continue;
    const result = parseJson(tool.result);
    if (!isRecord(result) || result.success !== true || !isRecord(result.data) || result.data.status !== 200) continue;
    const body = result.data.body;
    if (!isRecord(body) || body.result !== true || !isRecord(body.data)) continue;
    const rows = body.data.endpoints ?? body.data.items;
    if (!Array.isArray(rows)) continue;
    for (const item of rows) {
      const row = parseOpenApiMetadata(item);
      if (row) summaries.set(catalogKey(row.method, row.path), row.summary);
    }
  }
  return summaries;
}

export function openApiOuterLabel(tool: OpenApiCallTool, summaries?: Map<string, string>): string | null {
  if (tool.name !== 'openapi_http') return null;
  const { method, path } = readCall(tool);
  if (!method && !path) return null;
  if (method && path && tool.openapi?.method === method && tool.openapi.path === path) return tool.openapi.summary;
  if (method && path) return summaries?.get(catalogKey(method, path)) || `${method} ${path}`;
  return path || method || null;
}
