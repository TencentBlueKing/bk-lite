import type { DataConnectionType } from "@/app/ops-analysis/types/dataConnection";

export const PASSWORD_PLACEHOLDER = "******";

export const formatJsonText = (value: unknown) => {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return "";
  }
  return JSON.stringify(value, null, 2);
};

export const parseJsonObject = (
  value: string | undefined,
  errorMessage: string,
) => {
  const text = (value || "").trim();
  if (!text) return {};
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed;
    }
  } catch {
    // fall through to a unified validation error
  }
  throw new Error(errorMessage);
};

export const DATABASE_FIELDS = ["host", "port", "database", "username", "password"] as const;

export function credentialFields(source: "elasticsearch" | "prometheus", auth?: string) {
  if (auth === "basic") return ["username", "password"];
  if (source === "elasticsearch" && auth === "api_key") return ["api_key"];
  if (source === "prometheus" && auth === "bearer") return ["token"];
  return [];
}

export function databaseConnectionConfig(values: Record<string, unknown>) {
  return {
    host: values.host,
    port: values.port,
    database: values.database,
    username: values.username,
    password: values.password,
  };
}

export function elasticsearchInlineConnectionConfig(connectionConfig: Record<string, unknown>) {
  const authType = connectionConfig.auth_type || "none";
  const config: Record<string, unknown> = {
    url: connectionConfig.url,
    auth_type: authType,
    timeout_seconds: connectionConfig.timeout_seconds ?? 30,
    index: connectionConfig.index,
  };
  if (String(connectionConfig.ca_cert || "").trim()) {
    config.ca_cert = connectionConfig.ca_cert;
  }
  if (authType === "basic") {
    config.username = connectionConfig.username;
    config.password = connectionConfig.password;
  }
  if (authType === "api_key") {
    config.api_key = connectionConfig.api_key;
  }
  return config;
}

type ConnectionFormValues = Record<string, unknown> & {
  headersText?: string;
  password?: string | null;
  api_key?: string | null;
};

export function libraryConnectionConfig(
  type: DataConnectionType,
  values: ConnectionFormValues,
  mode: "test" | "create" | "update",
  t: (key: string) => string,
): Record<string, unknown> {
  if (type === "rest_api") {
    return {
      base_url: values.base_url,
      headers: parseJsonObject(
        values.headersText,
        `${t("dataSource.headers")}${t("dataSource.jsonObjectRequired")}`,
      ),
    };
  }
  const config: Record<string, unknown> = type === "elasticsearch"
    ? elasticsearchInlineConnectionConfig(values)
    : databaseConnectionConfig(values);
  // 仅编辑保存时将空密文视为保留旧值。测试使用当前草稿，不补占位符。
  if (mode === "update") {
    if (Object.hasOwn(config, "password") && !values.password?.trim()) {
      config.password = PASSWORD_PLACEHOLDER;
    }
    if (Object.hasOwn(config, "api_key") && !values.api_key?.trim()) {
      config.api_key = PASSWORD_PLACEHOLDER;
    }
  }
  return config;
}

export function isSensitiveEndpointChanged(
  type: DataConnectionType,
  prev: Record<string, unknown>,
  config: Record<string, unknown>,
) {
  if (type === "rest_api") {
    return String(prev.base_url || prev.url || "") !== String(config.base_url || "")
      || JSON.stringify(prev.headers || {}) !== JSON.stringify(config.headers || {});
  }

  const isElastic = type === "elasticsearch";
  const fields = isElastic
    ? ["url", "auth_type", "username", "index", "ca_cert"]
    : ["host", "port", "database", "username"];
  const changed = fields.some((field) => {
    const fallback = field === "auth_type" ? "none" : "";
    return String(prev[field] ?? fallback) !== String(config[field] ?? fallback);
  });
  if (changed) return true;

  const secrets = isElastic ? ["password", "api_key"] : ["password"];
  return secrets.some((field) =>
    config[field] && config[field] !== PASSWORD_PLACEHOLDER && config[field] !== prev[field]
  );
}
