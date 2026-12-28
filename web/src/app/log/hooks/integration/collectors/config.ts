import { cloneDeep } from 'lodash';
import { v4 as uuidv4 } from 'uuid';
import { IntegrationLogInstance } from '@/app/log/types/integration';
import { TableDataItem } from '@/app/log/types';

interface PluginConfig { collector: string; collect_type: string }

export const getInitTableItems = ({ collector, collect_type }: PluginConfig) => ({
  instance_id: `${collector}-${collect_type}-${uuidv4()}`
});

export const getAutoParams = (
  pluginConfig: PluginConfig,
  content: Record<string, unknown>,
  config: TableDataItem,
  instanceCopy: 'deep' | 'shallow' = 'deep'
) => {
  const dataSource: IntegrationLogInstance[] = instanceCopy === 'deep'
    ? cloneDeep(config.dataSource || [])
    : config.dataSource || [];
  return {
    collector: pluginConfig.collector,
    collect_type: pluginConfig.collect_type,
    configs: [content],
    instances: dataSource.map((item: TableDataItem) => ({
      ...item,
      node_ids: [item.node_ids].flat()
    }))
  };
};

export const getEditParams = (
  formData: TableDataItem,
  configForm: TableDataItem,
  getContent: (formData: TableDataItem) => Record<string, unknown>
) => ({
  child: {
    ...cloneDeep(configForm?.child || {}),
    content: getContent(formData)
  }
});

export const getManualConfig = (formItems: React.ReactNode) => ({
  defaultForm: {},
  formItems,
  getParams: (row: TableDataItem) => ({
    instance_name: row.instance_name,
    instance_id: row.instance_id
  }),
  getConfigText: () => '--'
});
