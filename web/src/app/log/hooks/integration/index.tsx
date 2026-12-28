import { useMemo } from 'react';
import type { TableDataItem } from '@/app/log/types';
import { getPluginConfig, type LogCollectType } from './collectors/catalog';
import { useVectorConfig as useFileConfig } from './collectors/vector/file';
import { useVectorConfig as useDockerConfig } from './collectors/vector/docker';
import { useFilebeatConfig as useApacheConfig } from './collectors/filebeat/apache';
import { useNginxFilebeatConfig as useNginxConfig } from './collectors/filebeat/nginx';
import { useMysqlFilebeatConfig as useMysqlConfig } from './collectors/filebeat/mysql';
import { usePostgresqlFilebeatConfig as usePostgresqlConfig } from './collectors/filebeat/postgresql';
import { useRedisFilebeatConfig as useRedisConfig } from './collectors/filebeat/redis';
import { useMongodbFilebeatConfig as useMongodbConfig } from './collectors/filebeat/mongodb';
import { useKafkaFilebeatConfig as useKafkaConfig } from './collectors/filebeat/kafka';
import { useVectorConfig as useKafkaSubscribeConfig } from './collectors/vector/kafkaSubscribe';
import { useRabbitmqFilebeatConfig as useRabbitmqConfig } from './collectors/filebeat/rabbitmq';
import { useElasticsearchFilebeatConfig as useElasticsearchConfig } from './collectors/filebeat/elasticsearch';
import { useWinlogbeatConfig } from './collectors/winlogbeat/winlogbeat';
import { usePacketbeatConfig as useHttpConfig } from './collectors/packetbeat/http';
import { useAuditbeatConfig as useFileIntegrityConfig } from './collectors/auditbeat/fileIntegrity';
import { usePacketbeatConfig as useFlowsConfig } from './collectors/packetbeat/flows';

interface ConfigRequest {
  mode: 'manual' | 'auto' | 'edit';
  type: string;
  collector: string;
  dataSource?: TableDataItem[];
  onTableDataChange?: (data: TableDataItem[]) => void;
}

interface CollectorPlugin {
  getConfig: (data: ConfigRequest) => TableDataItem;
}

export const useCollectTypeConfig = () => {
  const plugins: Record<LogCollectType, CollectorPlugin> = {
    file: useFileConfig(),
    docker: useDockerConfig(),
    apache: useApacheConfig(),
    nginx: useNginxConfig(),
    mysql: useMysqlConfig(),
    postgresql: usePostgresqlConfig(),
    redis: useRedisConfig(),
    mongodb: useMongodbConfig(),
    kafka: useKafkaConfig(),
    kafka_subscribe: useKafkaSubscribeConfig(),
    rabbitmq: useRabbitmqConfig(),
    elasticsearch: useElasticsearchConfig(),
    winlogbeat: useWinlogbeatConfig(),
    http: useHttpConfig(),
    file_integrity: useFileIntegrityConfig(),
    flows: useFlowsConfig()
  };

  const configs = useMemo(() => Object.fromEntries(
    (Object.keys(plugins) as LogCollectType[]).map((type) => {
      const { collector } = getPluginConfig(type);
      return [type, { type, plugins: { [collector]: plugins[type] } }];
    })
  ), []);

  const getCollectTypeConfig = (data: ConfigRequest): TableDataItem => {
    const config = configs[data.type]?.plugins?.[data.collector]?.getConfig(data);
    if (config) return config;

    const empty = { collector: '', icon: '' };
    if (data.mode === 'auto') {
      return {
        ...empty,
        formItems: null,
        initTableItems: {},
        defaultForm: {},
        columns: [],
        getParams: () => ({})
      };
    }
    return {
      ...empty,
      getParams: () => ({ instance_id: '', instance_name: '' }),
      getFormItems: () => null,
      configText: ''
    };
  };

  return { configs, getCollectTypeConfig };
};
