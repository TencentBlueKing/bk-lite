import type React from 'react';

export interface CachedPluginForm {
  key: string;
  items: React.ReactNode;
}

export const EMPTY_PLUGIN_FORM_CACHE: CachedPluginForm = {
  key: '',
  items: null,
};

/**
 * 试运行会反复重渲染接入页。formItems 里的 CodeEditor 换成新元素就会卸载，
 * 脚本内容被清空。缓存键只含插件身份和节点列表；命中时必须交还同一棵元素。
 * 地域 options / loading / 刷新回调不写进缓存键，改由 CloudRegionFormProvider 下发。
 */
export function nextCachedPluginForm(
  cache: CachedPluginForm,
  pluginId: string | number | null | undefined,
  cacheKey: string,
  nextItems: React.ReactNode
): CachedPluginForm {
  if (!pluginId) {
    return EMPTY_PLUGIN_FORM_CACHE;
  }
  if (cache.key !== cacheKey) {
    return {
      key: nextItems ? cacheKey : '',
      items: nextItems || null,
    };
  }
  return cache;
}
