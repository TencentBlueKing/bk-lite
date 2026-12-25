import { v4 as uuidv4 } from "uuid";
import {
  DataSourcePreviewResult,
  DataSourceSourceType,
  DatasourceItem,
  ParamItem,
  ResponseFieldDefinition,
} from "@/app/ops-analysis/types/dataSource";
import {
  getDateRangeTimezone,
  resolveDateRange,
  validateDateRangeValue,
  type DateRangeResolutionContext,
} from "@/app/ops-analysis/utils/dateRange";
import {
  ensurePrometheusQueryRequired,
  isBindableDataSourceParamType,
} from "@/app/ops-analysis/utils/dataSourceParamContract";
import { migrateParamItemsFromStringList } from "@/app/ops-analysis/utils/stringParamMultipleMigrate";
import { missingRequiredParams } from "@/app/ops-analysis/utils/requiredParams";

export const SOURCE_TYPE_NATS: DataSourceSourceType = "nats";
export const SOURCE_TYPE_MYSQL: DataSourceSourceType = "mysql";
export const SOURCE_TYPE_POSTGRESQL: DataSourceSourceType = "postgresql";
export const SOURCE_TYPE_REST_API: DataSourceSourceType = "rest_api";
export const SOURCE_TYPE_EXCEL: DataSourceSourceType = "excel";
export const SOURCE_TYPE_PROMETHEUS: DataSourceSourceType = "prometheus";
export const SOURCE_TYPE_ELASTICSEARCH: DataSourceSourceType = "elasticsearch";

type PrometheusLabel = (id: string, defaultMessage?: string) => string;

export const ELASTICSEARCH_DEFAULT_QUERY_BODY = `{
  "size": 100,
  "query": {
    "match_all": {}
  }
}`;

export const PROMETHEUS_DEFAULT_CHART_TYPES = [
  "line",
  "bar",
  "single",
  "pie",
  "multiValue",
  "gauge",
  "table",
  "topN",
] as const;

export function createPrometheusDefaultParams(
  translate?: PrometheusLabel,
): ParamItem[] {
  const t: PrometheusLabel =
    translate ?? ((_id, defaultMessage) => defaultMessage ?? "");
  return [
    {
      id: uuidv4(),
      name: "query",
      alias_name: "PromQL",
      type: "string",
      filterType: "params",
      value: "",
      required: true,
    },
    {
      id: uuidv4(),
      name: "query_type",
      alias_name: t("dataSource.queryType", "查询类型"),
      type: "string",
      filterType: "params",
      value: "range",
      inputConfig: {
        control: "select",
        optionsSource: {
          type: "static",
          staticItems: [
            { label: "range", value: "range" },
            { label: "instant", value: "instant" },
          ],
        },
      },
    },
    {
      id: uuidv4(),
      name: "time_range",
      alias_name: t("dataSource.paramTypes.timeRange", "时间范围"),
      type: "timeRange",
      filterType: "filter",
      value: 60,
    },
    {
      id: uuidv4(),
      name: "step",
      alias_name: "Step",
      type: "string",
      filterType: "params",
      value: "1m",
    },
    {
      id: uuidv4(),
      name: "max_series",
      alias_name: t("dataSource.maxSeries", "最大序列数"),
      type: "number",
      filterType: "params",
      value: 20,
    },
  ];
}
export const TABLE_CHART_TYPE = "table";
// 消费记录数组；折线/柱状沿用 name/value 或 name/count，其余按各自字段配置展示。
export const TABULAR_CHART_TYPES = [
  "line",
  "bar",
  "pie",
  "single",
  "multiValue",
  "gauge",
  TABLE_CHART_TYPE,
  "eventTable",
  "eventTimeline",
  "topN",
  "radar",
  "cardList",
  "nodeGraph",
];

export function normalizeTabularChartTypes(chartTypes?: string[]): string[] {
  const selected = chartTypes || [];
  if (!selected.length) {
    return [];
  }
  const supported = selected.filter((type) =>
    TABULAR_CHART_TYPES.includes(type),
  );
  return supported.length ? supported : [TABLE_CHART_TYPE];
}

export function resolveDatasourceFormChartTypes(
  sourceType: DataSourceSourceType | undefined,
  chartTypes?: string[] | null,
): string[] {
  const selected = Array.isArray(chartTypes) ? chartTypes : [];
  if (
    !sourceType
    || sourceType === SOURCE_TYPE_NATS
    || sourceType === SOURCE_TYPE_PROMETHEUS
  ) {
    return selected;
  }
  return normalizeTabularChartTypes(selected);
}

export const PASSWORD_PLACEHOLDER = "******";

export interface TransformConfig {
  enabled: boolean;
  query: string;
  script?: string;
}

function transformText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** 与后端 is_legacy_enabled_python 一致：开关开着、脚本去空白后非空、且没有可用查询。 */
export function isLegacyEnabledPython(value: unknown): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const config = value as Record<string, unknown>;
  if (!config.enabled) return false;
  return Boolean(transformText(config.script).trim()) && !transformText(config.query).trim();
}

export type TransformQueryMessageKey =
  | "dataSource.transform.switchToQuery"
  | "dataSource.transform.queryRequired";

export function transformQueryValidationMessageKey(input: {
  enabled?: unknown;
  query?: unknown;
  script?: unknown;
}): TransformQueryMessageKey | null {
  if (!input.enabled) return null;
  if (transformText(input.query).trim()) return null;
  if (
    isLegacyEnabledPython({
      enabled: true,
      query: input.query,
      script: input.script,
    })
  ) {
    return "dataSource.transform.switchToQuery";
  }
  return "dataSource.transform.queryRequired";
}

export function createDefaultTransformConfig(
  partial?: {
    enabled?: boolean;
    query?: string;
    script?: string;
  } | null,
): TransformConfig {
  const query = transformText(partial?.query);
  const config: TransformConfig = {
    enabled: Boolean(partial?.enabled),
    query,
  };
  const script = transformText(partial?.script);
  if (config.enabled && !query.trim() && script.trim()) {
    config.script = script;
  }
  return config;
}

export function normalizeTransformConfig(value: unknown): TransformConfig {
  const config =
    value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  return createDefaultTransformConfig({
    enabled: Boolean(config.enabled),
    query: typeof config.query === "string" ? config.query : "",
    script: typeof config.script === "string" ? config.script : "",
  });
}

export const DISABLED_TRANSFORM_CONFIG: TransformConfig = {
  enabled: false,
  query: "",
};

export function transformConfigForSourceType(
  sourceType: DataSourceSourceType,
  value: unknown,
): TransformConfig {
  if (sourceType === SOURCE_TYPE_REST_API || sourceType === SOURCE_TYPE_EXCEL) {
    return normalizeTransformConfig(value);
  }
  return { ...DISABLED_TRANSFORM_CONFIG };
}

export function normalizePrometheusTimeRange(
  value: unknown,
): string[] | number | undefined {
  if (typeof value === "number" && value > 0) {
    const end = new Date();
    const start = new Date(end.getTime() - value * 60 * 1000);
    return [start.toISOString(), end.toISOString()];
  }
  if (Array.isArray(value) && value.length === 2) {
    return value.map((part) =>
      typeof part === "number" && Number.isFinite(new Date(part).getTime())
        ? new Date(part).toISOString()
        : String(part),
    );
  }
  return undefined;
}

export function prometheusTimeRangeToMinutes(value: unknown): number {
  if (typeof value === "number" && value > 0) {
    return value;
  }
  if (Array.isArray(value) && value.length === 2) {
    const start = new Date(String(value[0])).getTime();
    const end = new Date(String(value[1])).getTime();
    if (!Number.isNaN(start) && !Number.isNaN(end) && end > start) {
      return Math.max(1, Math.round((end - start) / 60000));
    }
  }
  return 60;
}

export type SchemaField = ResponseFieldDefinition & { id: string };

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

export const createDefaultParam = (): ParamItem => ({
  id: uuidv4(),
  name: "",
  value: "",
  type: "string",
  filterType: "fixed",
  alias_name: "",
});

export const createDefaultSchemaField = (): SchemaField => ({
  id: uuidv4(),
  key: "",
  title: "",
  value_type: "string",
  description: "",
});

export const validateParams = (
  currentParams: ParamItem[],
  options?: { sourceType?: DataSourceSourceType },
) => {
  const nameCount: { [key: string]: number } = {};
  const duplicateNames: string[] = [];
  const emptyNames: string[] = [];
  const emptyAliases: string[] = [];
  const invalidDateRangeIds: string[] = [];
  const invalidFilterBindingIds: string[] = [];
  let hasInvalidDateRange = false;

  currentParams.forEach((param) => {
    if (param.name && param.name.trim()) {
      nameCount[param.name] = (nameCount[param.name] || 0) + 1;
    } else if (param.id) {
      emptyNames.push(param.id);
    }

    if ((!param.alias_name || !param.alias_name.trim()) && param.id) {
      emptyAliases.push(param.id);
    }

    if (param.type === "dateRange" && !validateDateRangeValue(param.value).valid) {
      hasInvalidDateRange = true;
      if (param.id) invalidDateRangeIds.push(param.id);
    }

    if (
      param.filterType === "filter" &&
      !isBindableDataSourceParamType(param.type) &&
      param.id
    ) {
      invalidFilterBindingIds.push(param.id);
    }
  });

  Object.keys(nameCount).forEach((name) => {
    if (nameCount[name] > 1) {
      duplicateNames.push(name);
    }
  });

  const validParams = currentParams.filter(
    (param) => param.name && param.name.trim(),
  );
  const fixedParams = validParams.filter((param) => param.filterType === "fixed");
  const missingFixedParams = missingRequiredParams(
    fixedParams,
    Object.fromEntries(fixedParams.map(({ name, value }) => [name, value])),
  );
  const hasEmptyFixedValue = missingFixedParams.length > 0;

  const sourceType = options?.sourceType;
  const restrictsDeclaredParams = isRestrictedDeclaredParamSource(sourceType);
  const requiresIdentifierName = requiresIdentifierParamName(sourceType);
  const identifierName = /^[A-Za-z_][A-Za-z0-9_]*$/;
  const invalidNameIds: string[] = [];
  const rangeCount = validParams.filter(
    (param) => param.type === "timeRange" || param.type === "dateRange",
  ).length;
  const hasTooManyRanges = restrictsDeclaredParams && rangeCount > 1;
  const hasConditionFilter =
    restrictsDeclaredParams &&
    validParams.some((param) => param.type === "conditionFilter");
  if (requiresIdentifierName) {
    validParams.forEach((param) => {
      if (param.id && !identifierName.test(param.name)) {
        invalidNameIds.push(param.id);
      }
    });
  }

  return {
    duplicateNames,
    emptyNames,
    emptyAliases,
    invalidDateRangeIds,
    invalidFilterBindingIds,
    invalidNameIds,
    hasTooManyRanges,
    hasConditionFilter,
    missingFixedParams,
    hasEmptyFixedValue,
    isValid:
      duplicateNames.length === 0 &&
      emptyNames.length === 0 &&
      emptyAliases.length === 0 &&
      !hasInvalidDateRange &&
      invalidFilterBindingIds.length === 0 &&
      invalidNameIds.length === 0 &&
      !hasTooManyRanges &&
      !hasConditionFilter &&
      !hasEmptyFixedValue,
  };
};

export const validateSchemaFields = (fields: SchemaField[]) => {
  const keyCount: { [key: string]: number } = {};
  const duplicateFieldKeys: string[] = [];
  const emptyFieldKeys = fields
    .filter((field) => !field.key || !field.key.trim())
    .map((field) => field.id);

  fields.forEach((field) => {
    if (field.key && field.key.trim()) {
      keyCount[field.key] = (keyCount[field.key] || 0) + 1;
    }
  });

  Object.keys(keyCount).forEach((key) => {
    if (keyCount[key] > 1) {
      duplicateFieldKeys.push(key);
    }
  });

  return {
    duplicateFieldKeys,
    emptyFieldKeys,
    isValid: duplicateFieldKeys.length === 0 && emptyFieldKeys.length === 0,
  };
};

export const normalizeFieldSchema = (schemaFields: SchemaField[]) =>
  schemaFields.map(({ key, title, value_type, description }) => ({
    key: key.trim(),
    title: title.trim(),
    value_type,
    description: description?.trim() || "",
  }));

export const normalizeParams = (params: ParamItem[]) =>
  params
    .filter((param) => param.name && param.name.trim())
    .map((param) => ({
      name: param.name,
      alias_name: param.alias_name,
      type: param.type,
      filterType: param.filterType,
      value: param.value,
      ...(param.required !== undefined && { required: param.required }),
    }));

export const resolvePreviewParams = (
  params: ParamItem[],
  context: DateRangeResolutionContext = {
    referenceNow: Date.now(),
    timezone: getDateRangeTimezone(),
  },
) =>
  normalizeParams(params).map((param) => {
    if (param.type !== "dateRange") return param;
    const resolved = resolveDateRange(param.value, context);
    return resolved ? { ...param, value: resolved } : param;
  });

function elasticsearchQueryConfig(
  queryConfig: Record<string, any>,
  t: (key: string) => string,
) {
  const bodyText =
    typeof queryConfig.body === "string"
      ? queryConfig.body
      : formatJsonText(queryConfig.body);
  return {
    body: parseJsonObject(
      bodyText,
      `${t("dataSource.queryDsl")}${t("dataSource.jsonObjectRequired")}`,
    ),
  };
}

function elasticsearchInlineConnectionConfig(connectionConfig: Record<string, any>) {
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

export const buildConnectorPayload = (
  values: any,
  options: {
    excelFileName?: string;
    hasNewExcelFile?: boolean;
    previewData?: DataSourcePreviewResult | null;
    t: (key: string) => string;
  },
) => {
  const currentSourceType =
    (values.source_type as DataSourceSourceType) || SOURCE_TYPE_NATS;
  const connectionConfig = values.connection_config || {};
  const queryConfig = values.query_config || {};
  const connectionId = values.connection;
  const useSharedConnection =
    !!connectionId &&
    values.connection_mode !== "inline" &&
    (currentSourceType === SOURCE_TYPE_MYSQL ||
      currentSourceType === SOURCE_TYPE_POSTGRESQL ||
      currentSourceType === SOURCE_TYPE_REST_API ||
      currentSourceType === SOURCE_TYPE_ELASTICSEARCH);

  if (currentSourceType === SOURCE_TYPE_REST_API) {
    if (useSharedConnection) {
      return {
        source_type: currentSourceType,
        connection: connectionId,
        connection_overrides: {
          path: values.connection_overrides?.path || "",
          method: connectionConfig.method || "GET",
          timeout: connectionConfig.timeout || 10,
        },
        connection_config: {
          method: connectionConfig.method || "GET",
          timeout: connectionConfig.timeout || 10,
        },
        query_config: {
          response_path: queryConfig.response_path || "",
          params: parseJsonObject(
            queryConfig.paramsText,
            `${options.t("dataSource.urlParams")}${options.t("dataSource.jsonObjectRequired")}`,
          ),
          body: parseJsonObject(
            queryConfig.bodyText,
            `${options.t("dataSource.requestBody")}${options.t("dataSource.jsonObjectRequired")}`,
          ),
        },
        transform_config: normalizeTransformConfig(values.transform_config),
      };
    }
    return {
      source_type: currentSourceType,
      connection: null,
      connection_overrides: {},
      connection_config: {
        url: connectionConfig.url,
        method: connectionConfig.method || "GET",
        timeout: connectionConfig.timeout || 10,
        headers: parseJsonObject(
          connectionConfig.headersText,
          `${options.t("dataSource.headers")}${options.t("dataSource.jsonObjectRequired")}`,
        ),
      },
      query_config: {
        response_path: queryConfig.response_path || "",
        params: parseJsonObject(
          queryConfig.paramsText,
          `${options.t("dataSource.urlParams")}${options.t("dataSource.jsonObjectRequired")}`,
        ),
        body: parseJsonObject(
          queryConfig.bodyText,
          `${options.t("dataSource.requestBody")}${options.t("dataSource.jsonObjectRequired")}`,
        ),
      },
      transform_config: normalizeTransformConfig(values.transform_config),
    };
  }

  if (
    currentSourceType === SOURCE_TYPE_MYSQL ||
    currentSourceType === SOURCE_TYPE_POSTGRESQL
  ) {
    if (useSharedConnection) {
      return {
        source_type: currentSourceType,
        connection: connectionId,
        connection_overrides: {
          ...(values.connection_overrides?.database
            ? { database: values.connection_overrides.database }
            : {}),
        },
        connection_config: {},
        query_config: {
          table: queryConfig.table || "",
          sql: queryConfig.sql || "",
        },
        transform_config: transformConfigForSourceType(currentSourceType, values.transform_config),
      };
    }
    return {
      source_type: currentSourceType,
      connection: null,
      connection_overrides: {},
      connection_config: {
        host: connectionConfig.host,
        port: connectionConfig.port,
        database: connectionConfig.database,
        username: connectionConfig.username,
        password: connectionConfig.password,
      },
      query_config: {
        table: queryConfig.table || "",
        sql: queryConfig.sql || "",
      },
      transform_config: transformConfigForSourceType(currentSourceType, values.transform_config),
    };
  }

  if (currentSourceType === SOURCE_TYPE_EXCEL) {
    const preservedQuery = {
      ...(queryConfig.sheet_name ? { sheet_name: queryConfig.sheet_name } : {}),
    };
    // 仅保留表单/存量里的 imported_items，禁止用 preview 样例写回（preview 是截断样例）。
    // 重新上传时也先保留存量，等物化成功后再由后端清掉，避免 submit 失败后数据源不可用。
    const legacyItems = Array.isArray(queryConfig.imported_items)
      ? queryConfig.imported_items
      : [];
    const legacyFields = Array.isArray(queryConfig.imported_fields)
      ? queryConfig.imported_fields
      : [];
    const hasLegacy = legacyItems.length > 0;
    return {
      source_type: currentSourceType,
      connection: null,
      connection_overrides: {},
      connection_config: {
        filename: options.excelFileName || connectionConfig.filename || "",
      },
      query_config: {
        ...preservedQuery,
        ...(hasLegacy
          ? {
            imported_items: legacyItems,
            imported_fields: legacyFields,
            imported_count:
                queryConfig.imported_count || legacyItems.length || 0,
          }
          : {}),
      },
      transform_config: normalizeTransformConfig(values.transform_config),
    };
  }

  if (currentSourceType === SOURCE_TYPE_ELASTICSEARCH) {
    const queryConfigPayload = elasticsearchQueryConfig(queryConfig, options.t);
    if (useSharedConnection) {
      const overrideIndex = String(values.connection_overrides?.index || "").trim();
      return {
        source_type: currentSourceType,
        connection: connectionId,
        connection_overrides: overrideIndex ? { index: overrideIndex } : {},
        connection_config: {},
        query_config: queryConfigPayload,
        transform_config: transformConfigForSourceType(currentSourceType, values.transform_config),
      };
    }
    return {
      source_type: currentSourceType,
      connection: null,
      connection_overrides: {},
      connection_config: elasticsearchInlineConnectionConfig(connectionConfig),
      query_config: queryConfigPayload,
      transform_config: transformConfigForSourceType(currentSourceType, values.transform_config),
    };
  }

  if (currentSourceType === SOURCE_TYPE_PROMETHEUS) {
    const authType = connectionConfig.auth_type || "none";
    const prometheusConnectionConfig: Record<string, unknown> = {
      url: connectionConfig.url,
      auth_type: authType,
    };
    if (
      connectionConfig.timeout_seconds !== undefined &&
      connectionConfig.timeout_seconds !== null &&
      connectionConfig.timeout_seconds !== ""
    ) {
      prometheusConnectionConfig.timeout_seconds =
        connectionConfig.timeout_seconds;
    }
    if (authType === "basic") {
      prometheusConnectionConfig.username = connectionConfig.username;
      prometheusConnectionConfig.password = connectionConfig.password;
    }
    if (authType === "bearer") {
      prometheusConnectionConfig.token = connectionConfig.token;
    }
    const queryType = queryConfig.query_type || "range";
    const normalizedQueryConfig: Record<string, unknown> = {
      query: queryConfig.query || "",
      query_type: queryType,
      step: queryConfig.step || "1m",
      max_series: queryConfig.max_series ?? 20,
    };
    if (queryType === "range") {
      const timeRange = normalizePrometheusTimeRange(queryConfig.time_range);
      if (timeRange) {
        normalizedQueryConfig.time_range = timeRange;
      }
    }
    return {
      source_type: currentSourceType,
      connection: null,
      connection_overrides: {},
      connection_config: prometheusConnectionConfig,
      query_config: normalizedQueryConfig,
      transform_config: transformConfigForSourceType(currentSourceType, values.transform_config),
    };
  }

  return {
    source_type: currentSourceType,
    connection: null,
    connection_overrides: {},
    connection_config: {},
    query_config: {},
    transform_config: transformConfigForSourceType(currentSourceType, values.transform_config),
  };
};

export function splitRestUrlForConnectionLibrary(
  url: string,
): { baseUrl: string; path: string } {
  const raw = (url || "").trim();
  if (!raw) {
    return { baseUrl: "", path: "" };
  }
  try {
    const parsed = new URL(raw);
    const baseUrl = `${parsed.protocol}//${parsed.host}`;
    let path = parsed.pathname || "";
    if (parsed.search) {
      path = `${path}${parsed.search}`;
    }
    if (path === "/") {
      path = "";
    }
    return { baseUrl: baseUrl || raw, path };
  } catch {
    return { baseUrl: raw, path: "" };
  }
}

export function shouldCreateLibraryConnectionFromForm(
  currentRow?: {
    id?: number;
    connection?: number | null;
    connection_id?: number | null;
    source_type?: DataSourceSourceType;
  } | null,
  sourceType?: DataSourceSourceType,
): boolean {
  if (!currentRow?.id) {
    return true;
  }
  if (currentRow.connection || currentRow.connection_id) {
    return true;
  }
  if (sourceType && currentRow.source_type && sourceType !== currentRow.source_type) {
    return true;
  }
  return false;
}

export function canExtractConnectionFromDatasourceForm(values: any): boolean {
  const sourceType =
    (values?.source_type as DataSourceSourceType) || SOURCE_TYPE_NATS;
  const connectionConfig = values?.connection_config || {};

  if (sourceType === SOURCE_TYPE_REST_API) {
    return Boolean(String(connectionConfig.url || "").trim());
  }

  if (sourceType === SOURCE_TYPE_MYSQL || sourceType === SOURCE_TYPE_POSTGRESQL) {
    return ["host", "port", "database", "username", "password"].every((key) => {
      const value = connectionConfig[key];
      return value !== undefined && value !== null && String(value).trim() !== "";
    });
  }

  if (sourceType === SOURCE_TYPE_ELASTICSEARCH) {
    const authType = connectionConfig.auth_type || "none";
    const required = ["url", "index"];
    if (authType === "basic") {
      required.push("username", "password");
    }
    if (authType === "api_key") {
      required.push("api_key");
    }
    return required.every((key) => {
      const value = connectionConfig[key];
      return value !== undefined && value !== null && String(value).trim() !== "";
    });
  }

  return false;
}

/** 从数据源表单组装连接库 config / overrides；名称与描述由调用方传入，不做默认填充。 */
export function buildConnectionLibraryCreateFromDatasourceForm(
  values: any,
  options: {
    t: (key: string, ...args: any[]) => string;
    name: string;
    description?: string;
  },
): {
  createPayload: {
    name: string;
    connection_type: DataSourceSourceType;
    description: string;
    groups: any[];
    is_active: boolean;
    config: Record<string, unknown>;
  };
  connectionOverrides: Record<string, unknown>;
  inlineConnectionConfig: Record<string, unknown>;
} {
  const sourceType =
    (values.source_type as DataSourceSourceType) || SOURCE_TYPE_NATS;
  const connectionConfig = values.connection_config || {};
  const name = String(options.name || "").trim();
  if (!name) {
    throw new Error(
      `${options.t("dataConnection.name")}${options.t("common.inputMsg")}`,
    );
  }
  const description = String(options.description || "").trim();
  const groups = Array.isArray(values.groups) ? values.groups : [];

  if (sourceType === SOURCE_TYPE_REST_API) {
    const url = String(connectionConfig.url || "").trim();
    if (!url) {
      throw new Error(
        `${options.t("dataSource.url")}${options.t("common.inputMsg")}`,
      );
    }
    const { baseUrl, path } = splitRestUrlForConnectionLibrary(url);
    const headers = parseJsonObject(
      connectionConfig.headersText,
      `${options.t("dataSource.headers")}${options.t("dataSource.jsonObjectRequired")}`,
    );
    const method = connectionConfig.method || "GET";
    const timeout = connectionConfig.timeout || 10;
    return {
      createPayload: {
        name,
        connection_type: sourceType,
        description,
        groups,
        is_active: true,
        config: {
          base_url: baseUrl,
          headers,
          timeout,
        },
      },
      connectionOverrides: {
        path,
        method,
        timeout,
      },
      inlineConnectionConfig: {
        url,
        method,
        timeout,
        headers,
      },
    };
  }

  if (sourceType === SOURCE_TYPE_ELASTICSEARCH) {
    if (!canExtractConnectionFromDatasourceForm(values)) {
      throw new Error(options.t("common.inputMsg"));
    }
    const config = elasticsearchInlineConnectionConfig(connectionConfig);
    return {
      createPayload: {
        name,
        connection_type: sourceType,
        description,
        groups,
        is_active: true,
        config,
      },
      connectionOverrides: {},
      inlineConnectionConfig: config,
    };
  }

  if (sourceType === SOURCE_TYPE_MYSQL || sourceType === SOURCE_TYPE_POSTGRESQL) {
    const required = ["host", "port", "database", "username", "password"] as const;
    const missing = required.filter((key) => {
      const value = connectionConfig[key];
      return value === undefined || value === null || String(value).trim() === "";
    });
    if (missing.length) {
      throw new Error(options.t("common.inputMsg"));
    }
    return {
      createPayload: {
        name,
        connection_type: sourceType,
        description,
        groups,
        is_active: true,
        config: {
          host: connectionConfig.host,
          port: connectionConfig.port,
          database: connectionConfig.database,
          username: connectionConfig.username,
          password: connectionConfig.password,
        },
      },
      connectionOverrides: {},
      inlineConnectionConfig: {
        host: connectionConfig.host,
        port: connectionConfig.port,
        database: connectionConfig.database,
        username: connectionConfig.username,
        password: connectionConfig.password,
      },
    };
  }

  throw new Error(options.t("dataConnection.operationFailed"));
}

export function isBuiltinDatasource(row?: { is_build_in?: boolean }): boolean {
  return Boolean(row?.is_build_in);
}

export function isDatasourceDefinitionReadOnly(
  mode: string,
  row?: { is_build_in?: boolean },
): boolean {
  return mode === "view" || isBuiltinDatasource(row);
}

export function canEditBuiltinDatasourceGroups(
  isSuperUser: boolean,
  row?: { is_build_in?: boolean },
): boolean {
  return isBuiltinDatasource(row) && isSuperUser;
}

export function buildBuiltinGroupsPayload(groups: unknown): { groups: number[] } {
  return {
    groups: Array.isArray(groups)
      ? groups.filter((id) => Number.isInteger(id) && id > 0)
      : [],
  };
}

export interface DatasourceSourceFlags {
  isNatsSource: boolean;
  isRestApiSource: boolean;
  isPrometheusSource: boolean;
  isElasticsearchSource: boolean;
  isDatabaseSource: boolean;
  isExcelSource: boolean;
  supportsTransform: boolean;
  supportsSharedConnection: boolean;
}

const RESTRICTED_DECLARED_PARAM_SOURCES = new Set<DataSourceSourceType>([
  SOURCE_TYPE_MYSQL,
  SOURCE_TYPE_POSTGRESQL,
  SOURCE_TYPE_REST_API,
  SOURCE_TYPE_EXCEL,
  SOURCE_TYPE_ELASTICSEARCH,
]);

export function isRestrictedDeclaredParamSource(
  sourceType?: DataSourceSourceType,
): boolean {
  return sourceType != null && RESTRICTED_DECLARED_PARAM_SOURCES.has(sourceType);
}

export function requiresIdentifierParamName(
  sourceType?: DataSourceSourceType,
): boolean {
  return isRestrictedDeclaredParamSource(sourceType) && sourceType !== SOURCE_TYPE_EXCEL;
}

export function sourceShowsDeclaredParamTable(
  sourceType?: DataSourceSourceType,
): boolean {
  return (
    sourceType === SOURCE_TYPE_NATS
    || sourceType === SOURCE_TYPE_PROMETHEUS
    || isRestrictedDeclaredParamSource(sourceType)
  );
}

export function getDatasourceSourceFlags(
  sourceType?: DataSourceSourceType,
): DatasourceSourceFlags {
  const isNatsSource = sourceType === SOURCE_TYPE_NATS;
  const isRestApiSource = sourceType === SOURCE_TYPE_REST_API;
  const isPrometheusSource = sourceType === SOURCE_TYPE_PROMETHEUS;
  const isElasticsearchSource = sourceType === SOURCE_TYPE_ELASTICSEARCH;
  const isDatabaseSource =
    sourceType === SOURCE_TYPE_MYSQL || sourceType === SOURCE_TYPE_POSTGRESQL;
  const isExcelSource = sourceType === SOURCE_TYPE_EXCEL;
  return {
    isNatsSource,
    isRestApiSource,
    isPrometheusSource,
    isElasticsearchSource,
    isDatabaseSource,
    isExcelSource,
    supportsTransform: isRestApiSource || isExcelSource,
    supportsSharedConnection: isDatabaseSource || isRestApiSource || isElasticsearchSource,
  };
}

export function canSaveExcelWithoutNewFile(options: {
  isEdit: boolean;
  hasLegacyImported: boolean;
  excelStatus?: string;
  hasSavedSource?: boolean;
}): boolean {
  if (!options.isEdit) {
    return false;
  }
  return (
    options.hasLegacyImported ||
    options.excelStatus === "ready" ||
    options.excelStatus === "processing" ||
    options.excelStatus === "update_failed_using_previous" ||
    (options.excelStatus === "failed" && Boolean(options.hasSavedSource))
  );
}

export type DatasourcePreviewFieldName = string | (string | number)[];

export function getPreviewFieldNames(options: {
  sourceType: DataSourceSourceType;
  useSharedConnection: boolean;
  prometheusQueryType?: string;
  elasticsearchAuthType?: string;
}): DatasourcePreviewFieldName[] {
  const { sourceType, useSharedConnection, prometheusQueryType, elasticsearchAuthType } = options;
  if (sourceType === SOURCE_TYPE_REST_API) {
    if (useSharedConnection) {
      return ["source_type", "connection", ["connection_config", "method"]];
    }
    return [
      "source_type",
      ["connection_config", "url"],
      ["connection_config", "method"],
    ];
  }
  if (sourceType === SOURCE_TYPE_MYSQL || sourceType === SOURCE_TYPE_POSTGRESQL) {
    if (useSharedConnection) {
      return ["source_type", "connection"];
    }
    return [
      "source_type",
      ["connection_config", "host"],
      ["connection_config", "port"],
      ["connection_config", "database"],
      ["connection_config", "username"],
      ["connection_config", "password"],
    ];
  }
  if (sourceType === SOURCE_TYPE_ELASTICSEARCH) {
    const fieldNames: DatasourcePreviewFieldName[] = useSharedConnection
      ? ["source_type", "connection", ["query_config", "body"]]
      : [
        "source_type",
        ["connection_config", "url"],
        ["connection_config", "index"],
        ["query_config", "body"],
      ];
    if (!useSharedConnection && elasticsearchAuthType === "basic") {
      fieldNames.push(
        ["connection_config", "username"],
        ["connection_config", "password"],
      );
    }
    if (!useSharedConnection && elasticsearchAuthType === "api_key") {
      fieldNames.push(["connection_config", "api_key"]);
    }
    return fieldNames;
  }
  if (sourceType === SOURCE_TYPE_PROMETHEUS) {
    const fieldNames: DatasourcePreviewFieldName[] = [
      "source_type",
      ["connection_config", "url"],
      ["query_config", "query"],
      ["query_config", "query_type"],
    ];
    if (prometheusQueryType === "range") {
      fieldNames.push(["query_config", "time_range"]);
      fieldNames.push(["query_config", "step"]);
    }
    return fieldNames;
  }
  return ["source_type"];
}

export interface HydratedDatasourceFormState {
  formValues: Record<string, unknown>;
  params: ParamItem[];
  schemaFields: SchemaField[];
  excelPreview: DataSourcePreviewResult | null;
}

export function buildHydratedDatasourceFormState(
  row: DatasourceItem | undefined,
  options?: {
    selectedGroupId?: string | number;
    createId?: () => string;
    t?: (id: string) => string;
  },
): HydratedDatasourceFormState {
  const createId = options?.createId || uuidv4;

  if (!row) {
    return {
      formValues: {
        connection_mode: "connection",
        connection_config: {},
        query_config: {},
        transform_config: createDefaultTransformConfig(),
        ...(options?.selectedGroupId
          ? { groups: [options.selectedGroupId] }
          : {}),
      },
      params: [],
      schemaFields: [],
      excelPreview: null,
    };
  }

  const connectionConfig = row.connection_config || {};
  const queryConfig = row.query_config || {};
  const rowSourceType = row.source_type || SOURCE_TYPE_NATS;
  const hasConnection = !!(row.connection || row.connection_id);
  const prometheusConnectionConfig = { ...connectionConfig };
  if (rowSourceType === SOURCE_TYPE_PROMETHEUS) {
    if (prometheusConnectionConfig.password) {
      prometheusConnectionConfig.password = PASSWORD_PLACEHOLDER;
    }
    if (prometheusConnectionConfig.token) {
      prometheusConnectionConfig.token = PASSWORD_PLACEHOLDER;
    }
  }
  const elasticsearchBody =
    rowSourceType === SOURCE_TYPE_ELASTICSEARCH
      ? typeof queryConfig.body === "string"
        ? queryConfig.body
        : formatJsonText(queryConfig.body) || ELASTICSEARCH_DEFAULT_QUERY_BODY
      : undefined;

  const formValues: Record<string, unknown> = {
    ...row,
    source_type: rowSourceType,
    connection_mode: hasConnection ? "connection" : "inline",
    connection: row.connection || row.connection_id || undefined,
    connection_overrides: row.connection_overrides || {},
    namespaces: row.namespaces || [],
    groups: row.groups || [],
    chart_type: resolveDatasourceFormChartTypes(rowSourceType, row.chart_type),
    connection_config: {
      ...prometheusConnectionConfig,
      headersText: formatJsonText(connectionConfig.headers),
      password: connectionConfig.password
        ? PASSWORD_PLACEHOLDER
        : connectionConfig.password,
      ...(connectionConfig.api_key
        ? { api_key: PASSWORD_PLACEHOLDER }
        : {}),
    },
    query_config: {
      ...queryConfig,
      paramsText: formatJsonText(queryConfig.params),
      bodyText: formatJsonText(queryConfig.body),
      ...(rowSourceType === SOURCE_TYPE_PROMETHEUS
        ? {
          time_range: prometheusTimeRangeToMinutes(queryConfig.time_range),
          max_series: queryConfig.max_series ?? 20,
        }
        : {}),
      ...(elasticsearchBody !== undefined ? { body: elasticsearchBody } : {}),
    },
    transform_config: createDefaultTransformConfig(row.transform_config),
  };
  if (rowSourceType === SOURCE_TYPE_ELASTICSEARCH) {
    const storedQuery = formValues.query_config as Record<string, unknown>;
    delete storedQuery.time_field;
  }

  let excelPreview: DataSourcePreviewResult | null = null;
  if (
    row.source_type === SOURCE_TYPE_EXCEL &&
    Array.isArray(queryConfig.imported_items)
  ) {
    excelPreview = {
      items: queryConfig.imported_items,
      count:
        Number(queryConfig.imported_count) ||
        queryConfig.imported_items.length,
      fields: Array.isArray(queryConfig.imported_fields)
        ? queryConfig.imported_fields
        : [],
    };
  }

  const schemaFields = Array.isArray(row.field_schema)
    ? row.field_schema.map((field) => ({
      ...field,
      id: createId(),
    }))
    : [];

  const hasValidParams =
    row.params && Array.isArray(row.params) && row.params.length > 0;
  let params: ParamItem[] = [];
  if (hasValidParams) {
    const restoredParams = migrateParamItemsFromStringList(row.params).params.map(
      (param) => ({
        ...param,
        type: param.type || "string",
        filterType:
          param.filterType || (param.type === "timeRange" ? "filter" : "fixed"),
        id: param.id || createId(),
      }),
    );
    params =
      rowSourceType === SOURCE_TYPE_PROMETHEUS
        ? ensurePrometheusQueryRequired(restoredParams)
        : restoredParams;
  } else if (rowSourceType === SOURCE_TYPE_PROMETHEUS) {
    params = createPrometheusDefaultParams(options?.t);
  }

  return {
    formValues,
    params,
    schemaFields,
    excelPreview,
  };
}
