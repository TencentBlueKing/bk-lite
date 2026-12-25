export const MODULE_OBJECT_QUERY_PARAM = 'objId';

const ASSET_PATH = '/monitor/integration/asset';

/** 跳到接入资产页，定位对象/插件，并默认打开「可升级」过滤。 */
export const buildCollectNeedUpdateAssetUrl = (options?: {
  monitorObjectId?: number | string | null;
  pluginId?: number | string | null;
  needUpdate?: boolean;
}): string => {
  const params = new URLSearchParams();
  const objectId = options?.monitorObjectId;
  if (objectId != null && String(objectId).trim() !== '') {
    params.set(MODULE_OBJECT_QUERY_PARAM, String(objectId));
  }
  const pluginId = options?.pluginId;
  if (pluginId != null && String(pluginId).trim() !== '') {
    params.set('monitor_plugin_id', String(pluginId));
  }
  if (options?.needUpdate !== false) {
    params.set('need_update', '1');
  }
  const query = params.toString();
  return query ? `${ASSET_PATH}?${query}` : ASSET_PATH;
};
