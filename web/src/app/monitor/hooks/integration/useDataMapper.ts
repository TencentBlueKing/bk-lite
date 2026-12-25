import { toCreateValue, toEditValue, toFormValue, withOptionalFlag } from './fieldTransforms';
import {
  buildWebsiteRequestUrl,
  normalizeWebsiteRequestEntries,
  validateWebsiteRequestHeaders,
} from './http-request-config';

interface AutoRequestContext {
  config_type: string | string[];
  collect_type: string;
  collector: string;
  instance_type: string;
  objectId?: string;
  nodeList?: any[];
  instance_id?: string;
  config_type_field?: string; // 从表单字段获取config_type的字段名(如主机的metric_type)
  formFields?: any[]; // 表单字段配置数组，用于处理 transform_on_create
  tableColumns?: any[]; // 表格列配置数组，用于处理表格字段加密
}

/**
 * 数据映射和转换处理器
 * 负责在 JSON 配置和 API 请求之间进行数据转换
 */
export class DataMapper {
  /**
   * 统一的数据转换处理
   * @param value - 原始值
   * @param dataTransform - 转换配置
   * @param direction - 转换方向：'toForm' 回显到表单，'toApi' 提交到API
   * @param apiData - 完整的API数据（用于获取源值）
   * @param formData - 完整的表单数据（用于 to_api 拼接）
   */
  static transformValue(
    value: any,
    dataTransform: any,
    direction: 'toForm' | 'toApi',
    apiData?: any,
    formData?: any
  ): any {
    if (!dataTransform) return value;
    // 如果是字符串，直接作为路径使用（兼容旧格式）
    if (typeof dataTransform === 'string') {
      return direction === 'toForm' && apiData
        ? this.getNestedValue(apiData, dataTransform)
        : value;
    }
    const { origin_path, to_form, to_api } = dataTransform;
    if (direction === 'toForm' && apiData) {
      const path = origin_path && origin_path.includes('{{')
        ? this.resolvePathVariables(origin_path, apiData)
        : origin_path;
      return toFormValue(path ? this.getNestedValue(apiData, path) : value, to_form);
    }
    if (direction !== 'toApi' || !to_api) return value;

    let result = toEditValue(value, to_api);
    if (to_api.template && formData) {
      const rendered = this.applyTemplate(to_api.template, formData, {});
      result = to_api.array ? [rendered] : rendered;
    }
    return withOptionalFlag(result, to_api.flag);
  }

  /**
   * 只在密码会拼进 URL/DSN/连接串，或采集端按 credential_encoding=url 解码时编码。
   * HTTP 头、Basic、SDK、专用 password 字段使用凭据原值。
   * 服务端会在 UI 模板字段上标注 url_encode_secret，前后端共用这一结果。
   */
  static shouldUrlEncodeEncryptedSecret(
    fieldName: string,
    context: {
      collect_type?: string;
      config_type?: string | string[];
      formFields?: Array<{ name?: string; url_encode_secret?: boolean }>;
      tableColumns?: Array<{ name?: string; url_encode_secret?: boolean }>;
    }
  ): boolean {
    const name = String(fieldName || '');
    const fields = [...(context.formFields || []), ...(context.tableColumns || [])];
    const field = fields.find((item) => String(item?.name || '') === name);
    if (field && typeof field.url_encode_secret === 'boolean') {
      return field.url_encode_secret;
    }
    if (name === 'ENV_AUTH_PASSWORD' || name === 'ENV_PRIV_PASSWORD') {
      return false;
    }
    if (name === 'ENV_BEARER_TOKEN') {
      return false;
    }
    if (name === 'ENV_PASSWORD') {
      if (
        ['web', 'bkpull', 'custom_pull'].includes(
          String(context.collect_type || '')
        )
      ) {
        return false;
      }
      const pluginTypes = Array.isArray(context.config_type)
        ? context.config_type
        : context.config_type
          ? [context.config_type]
          : [];
      if (
        pluginTypes.some((type) =>
          [
            'qcloud',
            'windows_wmi',
            'cisco_meraki',
            'aliyun',
            'cnware',
            'custom_pull',
            'bkpull',
          ].includes(String(type))
        )
      ) {
        return false;
      }
    }
    return true;
  }

  private static buildCreateFields(formData: Record<string, any>, context: AutoRequestContext) {
    const fields: Record<string, any> = {};
    if (!context.formFields) return Object.assign(fields, formData);

    const nested = new Set<string>();
    context.formFields.forEach(({ name, encrypted, transform_on_create }: any) => {
      let value = formData[name];
      if (encrypted && value && this.shouldUrlEncodeEncryptedSecret(name, context)) {
        value = encodeURIComponent(String(value));
      }
      value = toCreateValue(value, transform_on_create);
      if (value === undefined) return;

      if (transform_on_create?.target_path) {
        this.setNestedValue(fields, transform_on_create.target_path, value);
        nested.add(name);
      } else {
        fields[name] = value;
      }
    });
    // 保留未配置字段，但不能覆盖已提交的空值，或重新添加写入嵌套路径的字段。
    Object.keys(formData).forEach((key) => {
      if (!nested.has(key) && !Object.prototype.hasOwnProperty.call(fields, key)) {
        fields[key] = formData[key];
      }
    });
    return fields;
  }

  /**
   * Auto 模式：将表单和表格数据转换为 API 请求参数
   */
  static transformAutoRequest(
    formData: any,
    tableData: any[],
    context: AutoRequestContext
  ) {
    const typeField = context.config_type_field;
    const selected = typeField && formData[typeField];
    const types = selected || context.config_type;
    const configTypes: string[] = Array.isArray(types) ? types : [types];
    if (typeField && selected) delete formData[typeField];

    const processedFormData = this.buildCreateFields(formData, context);
    if (context.instance_type === 'web') {
      processedFormData.request_params = normalizeWebsiteRequestEntries(
        processedFormData.request_params || [],
        '请求参数',
      );
      processedFormData.request_headers = validateWebsiteRequestHeaders(
        processedFormData.request_headers || []
      );
    }

    // 构建configs数组：每个config_type生成一个config
    const configs: Array<{ type: string; [field: string]: any }> = configTypes.map((type) => ({
      ...processedFormData,
      type // config的type字段
    }));
    // 转换 instances 部分
    const instances = tableData.map((row) => {
      // 从 row.node_ids 获取选中的节点 ID 数组
      // row.node_ids 可能是：
      // - 单选: 字符串 'node-001'
      // - 多选: 数组 ['node-001', 'node-002']
      // - 空值: null/undefined
      let nodeIds: string[] = [];
      if (Array.isArray(row.node_ids)) {
        nodeIds = row.node_ids;
      } else if (row.node_ids) {
        // 单选模式，将字符串转为数组
        nodeIds = [row.node_ids];
      }
      // 网络设备实例(Switch/Router/Firewall/Loadbalance)需要把
      // 选中节点的 cloud_region_id 透传到后端,后端
      // _extract_network_device_identity_parts 才会校验通过,
      // 否则抛 "network device instance requires cloud_region and ip"。
      // nodeList 由接入页通过 context.nodeList 传入,字段名以 NodeMgmt().node_list
      // 返回为准(可能含 id 或 value 两种 key 形式)。
      const firstNodeId = nodeIds[0];
      const matchedNode = firstNodeId
        ? context.nodeList?.find(
          (n: any) => n?.value === firstNodeId || n?.id === firstNodeId
        )
        : undefined;
      // 脚本采集必须沿用已选实例的存储键，不能再按模板哈希出新实例。
      const scriptCollect =
        String(context.collect_type || '') === 'script' ||
        String(row.collect_type || '') === 'script';
      let instance_id = row.instance_id;
      if (scriptCollect) {
        instance_id = String(row.storage_instance_key || row.instance_id || '');
      } else if (!instance_id && context.instance_id) {
        // form_fields（如 qcloud 的 username/region）在顶层表单，不在表格行；
        // 生成 instance_id 时需合并，否则 {{username}}/{{region}} 无法替换。
        const instanceValues = { ...processedFormData, ...row };
        if (
          formData.credential_source === 'vault' &&
          formData.vault_credential_id &&
          context.instance_id.includes('{{username}}') &&
          (instanceValues.username === undefined ||
            instanceValues.username === null ||
            instanceValues.username === '')
        ) {
          instanceValues.username = String(formData.vault_credential_id);
        }
        instance_id =
          context.instance_id === '{{uuid}}'
            ? String(row.key).replaceAll('-', '').toLowerCase()
            : this.hashInstanceId(
              this.applyTemplate(
                context.instance_id,
                instanceValues,
                context
              )
            );
      }
      // 过滤掉 key 字段和所有 _error 字段，并处理加密字段
      const cleanedInstanceData = Object.keys(row)
        .filter(
          (fieldKey) =>
            fieldKey !== 'key' &&
            fieldKey !== 'attach_instance_id' &&
            fieldKey !== 'native_interval' &&
            !fieldKey.endsWith('_error') &&
            !fieldKey.endsWith('_warning')
        )
        .reduce((acc, fieldKey) => {
          let fieldValue = row[fieldKey];
          const fieldConfig = context.tableColumns?.find(
            (f: any) => f.name === fieldKey
          );
          if (
            fieldConfig?.encrypted &&
            fieldValue &&
            this.shouldUrlEncodeEncryptedSecret(fieldKey, context)
          ) {
            fieldValue = encodeURIComponent(String(fieldValue));
          }
          acc[fieldKey] = fieldValue;
          return acc;
        }, {} as any);

      return {
        ...cleanedInstanceData,
        ...(context.instance_type === 'web'
          ? {
            request_url: buildWebsiteRequestUrl(
              String(row.url || ''),
              processedFormData.request_params || []
            )
          }
          : {}),
        instance_id,
        ...(scriptCollect && instance_id
          ? { storage_instance_key: instance_id }
          : {}),
        node_ids: nodeIds,
        instance_type: context.instance_type,
        // NodeSerializer.Meta.fields 输出的是 ForeignKey 字段名 cloud_region
        // (DRF 渲染为 PK 整数值,语义等价后端 cloud_region_id);
        // 老代码偶有 nodeList 项含 cloud_region_id,这里两条路径都吃。
        cloud_region_id:
          matchedNode?.cloud_region_id ?? matchedNode?.cloud_region
      };
    });

    return {
      collect_type: context.collect_type,
      collector: context.collector,
      configs,
      instances
    };
  }

  /**
   * 使用改进的哈希算法对字符串进行编码
   * 使用 FNV-1a 哈希算法生成64位哈希值，减少碰撞概率
   * 生成固定长度的 base64 字符串（16位），确保相同输入生成相同输出
   */
  static hashInstanceId(id: string): string {
    const instanceId = id || '';
    // FNV-1a 哈希算法 - 生成两个32位哈希值以获得64位哈希
    // 第一个32位哈希
    let hash1 = 2166136261; // FNV offset basis (32-bit)
    for (let i = 0; i < instanceId.length; i++) {
      hash1 ^= instanceId.charCodeAt(i);
      hash1 +=
        (hash1 << 1) +
        (hash1 << 4) +
        (hash1 << 7) +
        (hash1 << 8) +
        (hash1 << 24);
    }
    // 第二个32位哈希（加入字符串长度，确保不同长度的字符串哈希不同）
    let hash2 = 2166136261;
    hash2 ^= instanceId.length; // 将长度纳入哈希
    for (let i = instanceId.length - 1; i >= 0; i--) {
      hash2 ^= instanceId.charCodeAt(i);
      hash2 +=
        (hash2 << 1) +
        (hash2 << 4) +
        (hash2 << 7) +
        (hash2 << 8) +
        (hash2 << 24);
    }
    // 转为无符号32位整数并转为16进制（各8位）
    const hex1 = (hash1 >>> 0).toString(16).padStart(8, '0');
    const hex2 = (hash2 >>> 0).toString(16).padStart(8, '0');
    // 组合成64位哈希的十六进制表示
    const combined = hex1 + hex2;
    // base64 编码
    const b64 = btoa(combined);
    // 去除 '=' 填充符，取前16位（提供更多位数以减少碰撞）
    const result = b64.replace(/=/g, '').slice(0, 16);
    // 如果不足16位，用哈希值的字符填充（理论上不会发生）
    return result.padEnd(16, combined.slice(0, 16 - result.length));
  }

  /**
   * 应用模板（替换 {{变量}}）
   * 支持三种变量来源：
   * 1. data 中的直接字段：{{ip}}, {{instance_name}}
   * 2. context 中的字段：{{objectId}}, {{instance_type}}
   * 3. 从 node_ids 对应的节点中提取：{{cloud_region}}, {{node_name}} 等
   */
  private static applyTemplate(
    template: string,
    data: any,
    context: any
  ): string {
    let result = template;
    const replaceVars = (source: Record<string, any> | null | undefined) => {
      if (!source) return;
      const vars: Record<string, string> = {};
      Object.entries(source).forEach(([key, value]) => {
        if (value !== null && value !== undefined) {
          vars[key] = String(value);
        }
      });
      // UI 模板约定 {{cloud_region}}；节点可能只回 cloud_region 或 cloud_region_id。
      if (!vars.cloud_region && vars.cloud_region_id) {
        vars.cloud_region = vars.cloud_region_id;
      }
      // Host Remote 用 {{host}}，本地节点字段是 ip。
      if (!vars.host && vars.ip) {
        vars.host = vars.ip;
      }
      if (!vars.ip && vars.host) {
        vars.ip = vars.host;
      }
      Object.entries(vars).forEach(([key, value]) => {
        result = result.replace(new RegExp(`{{${key}}}`, 'g'), value);
      });
    };

    // 1. 替换数据字段（当前行的字段）
    replaceVars(data);
    // 2. 替换上下文字段
    replaceVars(context);
    // 3. 从节点数据中提取字段（如果有 node_ids 和 nodeList）
    if (data.node_ids && context.nodeList) {
      // 获取第一个选中的节点ID
      const firstNodeId = Array.isArray(data.node_ids)
        ? data.node_ids[0]
        : data.node_ids;
      if (firstNodeId) {
        // 在 nodeList 中查找对应的节点
        const node = context.nodeList.find(
          (n: any) => n.value === firstNodeId || n.id === firstNodeId
        );
        if (node) {
          replaceVars(node);
        }
      }
    }
    return result;
  }

  /**
   * 解析路径中的变量（如 {{config_id}}）
   * 从 apiData 中查找对应的值进行替换
   */
  static resolvePathVariables(path: string, apiData: any): string {
    let resolvedPath = path;
    // 匹配所有 {{variable}} 格式的变量
    const matches = path.match(/\{\{(\w+)\}\}/g);
    if (matches) {
      matches.forEach((match) => {
        const varName = match.slice(2, -2); // 去掉 {{ 和 }}
        // 尝试从常见位置获取变量值
        let varValue = apiData[varName] || apiData.child?.[varName];
        // 特殊处理：config_id 对应 child.id 的大写形式
        if (varName === 'config_id' && !varValue && apiData.child?.id) {
          varValue = String(apiData.child.id).toUpperCase();
        }
        if (varValue !== undefined) {
          resolvedPath = resolvedPath.replace(match, String(varValue));
        }
      });
    }
    return resolvedPath;
  }

  /**
   * 获取嵌套对象的值（支持点号路径，如 "agents[0].url"）
   */
  static getNestedValue(obj: any, path: string): any {
    // 处理数组索引，如 agents[0]
    const parts = path.split('.');
    let value = obj;
    for (const part of parts) {
      if (!value) return undefined;
      // 处理数组索引
      const arrayMatch = part.match(/^(\w+)\[(\d+)\]$/);
      if (arrayMatch) {
        const [, key, index] = arrayMatch;
        value = value[key]?.[parseInt(index, 10)];
      } else {
        value = value[part];
      }
    }
    return value;
  }

  /**
   * 设置嵌套对象的值（支持点号路径，如 "child.content.config.timeout"）
   */
  static setNestedValue(obj: any, path: string, value: any): void {
    const parts = path.split('.');
    let current = obj;
    for (let i = 0; i < parts.length - 1; i++) {
      const part = parts[i];
      // 处理数组索引
      const arrayMatch = part.match(/^(\w+)\[(\d+)\]$/);
      if (arrayMatch) {
        const [, key, index] = arrayMatch;
        if (!current[key]) current[key] = [];
        if (!current[key][parseInt(index, 10)]) {
          current[key][parseInt(index, 10)] = {};
        }
        current = current[key][parseInt(index, 10)];
      } else {
        if (!current[part]) current[part] = {};
        current = current[part];
      }
    }
    // 设置最后一个属性
    const lastPart = parts[parts.length - 1];
    const arrayMatch = lastPart.match(/^(\w+)\[(\d+)\]$/);
    if (arrayMatch) {
      const [, key, index] = arrayMatch;
      if (!current[key]) current[key] = [];
      current[key][parseInt(index, 10)] = value;
    } else {
      current[lastPart] = value;
    }
  }

  /**
   * 删除嵌套路径上的键。路径不存在时不创建中间对象。
   */
  static deleteNestedValue(obj: any, path: string): void {
    if (!obj || !path) return;
    const parts = path.split('.');
    let current = obj;
    for (let i = 0; i < parts.length - 1; i++) {
      if (!current) return;
      const part = parts[i];
      const arrayMatch = part.match(/^(\w+)\[(\d+)\]$/);
      if (arrayMatch) {
        current = current[arrayMatch[1]]?.[parseInt(arrayMatch[2], 10)];
      } else {
        current = current[part];
      }
    }
    if (!current) return;
    const lastPart = parts[parts.length - 1];
    const arrayMatch = lastPart.match(/^(\w+)\[(\d+)\]$/);
    if (arrayMatch) {
      const list = current[arrayMatch[1]];
      if (Array.isArray(list)) {
        delete list[parseInt(arrayMatch[2], 10)];
      }
      return;
    }
    delete current[lastPart];
  }
}
