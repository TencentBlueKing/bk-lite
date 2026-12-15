'use client';

import React, { createContext, useContext } from 'react';

export interface CloudRegionFormOption {
  label: string;
  value: string;
}

/**
 * 接入页把整棵 formItems 缓存在 ref 里，避免脚本调试重挂载清空 CodeEditor。
 * 地域 options / loading / 刷新回调不能冻在那棵树上，由这里实时下发。
 */
export interface CloudRegionFormState {
  regionOptions: CloudRegionFormOption[];
  loadingRegions: boolean;
  refreshRegions: () => void | Promise<unknown>;
  multiple: boolean;
}

const CloudRegionFormContext = createContext<CloudRegionFormState | null>(null);

export function CloudRegionFormProvider({
  value,
  children,
}: {
  value: CloudRegionFormState;
  children: React.ReactNode;
}) {
  return (
    <CloudRegionFormContext.Provider value={value}>
      {children}
    </CloudRegionFormContext.Provider>
  );
}

export function useCloudRegionFormState() {
  return useContext(CloudRegionFormContext);
}
