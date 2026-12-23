import React from 'react';
import { IntegrationLogInstance } from '@/app/log/types/integration';
import { TableDataItem } from '@/app/log/types';
import { useHttpPacketbeatFormItems } from '../../common/httpPacketbeatFormItems';
import { getAutoParams, getManualConfig, getInitTableItems, getEditParams } from '../config';

const getContent = (formData: TableDataItem): Record<string, unknown> => ({
  ports: Array.isArray(formData.ports)
    ? formData.ports.join(',')
    : formData.ports,
  capture_body: formData.capture_body || false
});

export const usePacketbeatConfig = () => {
  const commonFormItems = useHttpPacketbeatFormItems();
  const pluginConfig = {
    collector: 'Packetbeat',
    collect_type: 'http',
    icon: 'll-flows_网络流量'
  };

  return {
    getConfig: (extra: {
      dataSource?: IntegrationLogInstance[];
      mode: 'manual' | 'auto' | 'edit';
      onTableDataChange?: (data: IntegrationLogInstance[]) => void;
    }) => {
      const formItems = (
        <>
          {commonFormItems.getCommonFormItems({
            hiddenFormItems: {},
            disabledFormItems: {}
          })}
        </>
      );
      const configs = {
        auto: {
          formItems: commonFormItems.getCommonFormItems(),
          initTableItems: getInitTableItems(pluginConfig),
          defaultForm: {
            ports: [80, 8080, 8000, 5000, 8002],
            capture_body: false
          },
          columns: [],
          getParams: (row: IntegrationLogInstance, config: TableDataItem) =>
            getAutoParams(pluginConfig, { ...row, ...getContent(row) }, config)
        },
        edit: {
          formItems,
          getDefaultForm: (formData: TableDataItem) => {
            const content = formData?.child?.content;
            // 后端返回的结构是 content 数组，取第一个元素
            const httpConfig = Array.isArray(content)
              ? content[0]
              : content || {};
            // 处理 ports 回显
            let ports = httpConfig?.ports;
            if (typeof ports === 'string') {
              ports = ports.split(',').filter(Boolean);
            }
            // capture_body 回显：后端用 include_request_body 或 include_response_body
            const captureBody =
              httpConfig?.include_request_body ||
              httpConfig?.include_response_body ||
              false;
            return {
              ports: ports || null,
              capture_body: captureBody
            };
          },
          getParams: (formData: TableDataItem, configForm: TableDataItem) =>
            getEditParams(formData, configForm, getContent)
        },
        manual: getManualConfig(formItems)
      };
      return {
        ...pluginConfig,
        ...configs[extra.mode]
      };
    }
  };
};
