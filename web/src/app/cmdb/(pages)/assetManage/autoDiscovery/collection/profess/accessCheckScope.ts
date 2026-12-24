/** 除 K8s 和 IP 发现外，已保存配置采集任务和自定义插件都提供测试。 */
const ACCESS_CHECK_EXCLUDED_MODEL_IDS = new Set(['k8s', 'k8s_cluster', 'ip', 'ip_discovery']);

export function inAccessCheckScope(record: {
  model_id?: string;
  task_type?: string;
}): boolean {
  const modelId = String(record.model_id || '');
  const taskType = String(record.task_type || '');
  if (ACCESS_CHECK_EXCLUDED_MODEL_IDS.has(modelId) || taskType === 'k8s' || taskType === 'ip') {
    return false;
  }
  return true;
}

export function accessCheckDetailText(
  value: string,
  translate: (key: string, fallback?: string) => string,
) {
  if (!value) {
    return '';
  }
  const key = `Collection.accessCheck.${value}`;
  const text = translate(key, '');
  if (!text || text === key) {
    return translate('Collection.accessCheck.unknownDetail', '未能判定具体原因');
  }
  return text;
}
