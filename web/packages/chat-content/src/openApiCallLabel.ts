export interface OpenApiCallTool {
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
  return method || undefined;
}

function normalizePath(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const path = value.trim().split('?')[0].replace(/^\/+/, '');
  return path || undefined;
}

function catalogKey(method: string, path: string) {
  return `${method} ${path}`;
}

function indexCatalog(value: unknown, summaries: Map<string, string>) {
  if (Array.isArray(value)) {
    for (const item of value) {
      if (isRecord(item) && typeof item.method === 'string' && typeof item.path === 'string' && typeof item.summary === 'string') {
        const method = normalizeMethod(item.method);
        const path = normalizePath(item.path);
        const summary = item.summary.trim();
        if (method && path && summary) summaries.set(catalogKey(method, path), summary);
      }
      indexCatalog(item, summaries);
    }
    return;
  }
  if (!isRecord(value)) return;
  for (const nested of Object.values(value)) indexCatalog(nested, summaries);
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
    indexCatalog(parseJson(tool.result), summaries);
  }
  return summaries;
}

export function openApiOuterLabel(tool: OpenApiCallTool, summaries: Map<string, string>): string | null {
  if (tool.name !== 'openapi_http') return null;
  const { method, path } = readCall(tool);
  if (!method && !path) return null;
  if (method && path) return summaries.get(catalogKey(method, path)) || `${method} ${path}`;
  return path || method || null;
}
