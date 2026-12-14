import type { SelectTool, ToolVariable } from '@/app/opspilot/types/tool';

export const MONITOR_TOOL_CANONICAL_NAME = 'monitor';

interface MonitorToolConfigLike {
  name?: string;
  rawName?: string;
}

export const isMonitorToolConfig = (tool?: MonitorToolConfigLike | null) => (
  (tool?.rawName || tool?.name) === MONITOR_TOOL_CANONICAL_NAME
);

export const normalizeMonitorToolConfig = (tool: SelectTool): SelectTool => {
  if (!isMonitorToolConfig(tool)) {
    return tool;
  }

  return {
    ...tool,
    kwargs: [],
  };
};

export const normalizeMonitorToolConfigs = (tools: SelectTool[]): SelectTool[] => (
  tools.map(normalizeMonitorToolConfig)
);

export interface SkillSaveToolPayload {
  id?: number;
  name: string;
  icon?: string;
  kwargs: ToolVariable[];
  credential_source?: string;
  credential_id?: string;
  credential_name?: string;
}

function serializeTool(tool: SelectTool): SkillSaveToolPayload {
  const kwargs = normalizeMonitorToolConfig(tool).kwargs;
  const payload: SkillSaveToolPayload = {
    id: tool.id,
    name: tool.rawName || tool.name,
    icon: tool.icon,
    kwargs: (Array.isArray(kwargs) ? kwargs : []).filter(kwarg => kwarg.key),
  };
  if (payload.name === 'ssh' && tool.credential_source === 'vault' && tool.credential_id) {
    payload.credential_source = 'vault';
    payload.credential_id = tool.credential_id;
    payload.credential_name = tool.credential_name || '';
  }
  return payload;
}

export const buildSkillSaveTools = (tools: SelectTool[]) => tools.map(serializeTool);

/** Omit an untouched selection. An explicit empty selection means remove all bindings. */
export function skillToolUpdate(edited: SelectTool[] | null, saved: SelectTool[]): { tools?: SelectTool[] } {
  if (edited === null) return {};
  return { tools: edited.map(tool => saved.includes(tool) ? normalizeMonitorToolConfig(tool) : serializeTool(tool)) };
}

export const buildStudioRuntimeTools = (tools: SelectTool[]): SelectTool[] => (
  normalizeMonitorToolConfigs(tools)
);
