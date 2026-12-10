/** 工具变量参数 */
export interface ToolVariable {
  key: string;
  value: unknown;
  description?: string;
  type?: string;
  isRequired?: boolean;
  credential_source?: string;
  credential_id?: string;
  credential_name?: string;
}

/** MCP 工具定义 */
export interface MCPToolDefinition {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
}

/** 工具请求中的 params 结构 */
export interface ToolParams {
  name: string;
  url: string;
  kwargs: ToolVariable[];
  enable_auth: boolean;
  auth_token: string;
  transport?: string;
  credential_source?: string;
  credential_id?: string;
  credential_name?: string;
}

/** 工具创建/更新请求参数 */
export interface ToolPayload {
  name: string;
  description?: string;
  tags?: string[];
  system_tags?: string[];
  user_tags?: string[];
  team?: string[];
  url?: string;
  icon?: string;
  params?: ToolParams;
  tools?: MCPToolDefinition[];
  variables?: ToolVariable[];
  enable_auth?: boolean;
  auth_token?: string;
}

export interface Tool {
  id: string;
  name: string;
  /** 翻译后的展示名称（内置工具按当前语言返回，自定义工具回退为 name） */
  display_name?: string;
  description: string;
  icon: string;
  team: string[];
  tags: string[];
  system_tags?: string[];
  user_tags?: string[];
  tagList: string[];
  is_build_in: boolean;
  params: ToolParams;
  tools?: MCPToolDefinition[];
  permissions?: string[];
  enable_auth?: boolean;
  auth_token?: string;
  created_at?: string;
  updated_at?: string;
}

export interface FormValues {
  name: string;
  description: string;
  group: string[];
}

export interface SelectTool {
  id?: number;
  name: string;
  rawName?: string;
  icon?: string;
  description?: string;
  systemTags?: string[];
  userTags?: string[];
  kwargs?: ToolVariable[];
  credential_source?: string;
  credential_id?: string;
  credential_name?: string;
  /** false 表示外部 MCP；缺省或 true 表示内置工具 */
  isBuildIn?: boolean;
}

export interface TagOption {
  value: string;
  label: string;
}
