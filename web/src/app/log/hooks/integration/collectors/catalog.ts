const collectors = {
  file: { collector: 'Vector', icon: 'll-file_文件采集' },
  docker: { collector: 'Vector', icon: 'mm-docker_Docker' },
  apache: { collector: 'Filebeat', icon: 'mm-apache_Apache' },
  nginx: { collector: 'Filebeat', icon: 'mm-nginx_Nginx' },
  mysql: { collector: 'Filebeat', icon: 'mm-mysql_Mysql' },
  postgresql: { collector: 'Filebeat', icon: 'mm-postgresql_Postgresql' },
  redis: { collector: 'Filebeat', icon: 'mm-redis_Redis' },
  mongodb: { collector: 'Filebeat', icon: 'mm-mongodb_Mongodb' },
  kafka: { collector: 'Filebeat', icon: 'mm-kafka_Kafka' },
  kafka_subscribe: { collector: 'Vector', icon: 'mm-kafka_Kafka' },
  rabbitmq: { collector: 'Filebeat', icon: 'mm-rabbitmq_Rabbitmq' },
  elasticsearch: { collector: 'Filebeat', icon: 'mm-elasticsearch_Elasticsearch' },
  winlogbeat: { collector: 'Winlogbeat', icon: 'll-winlogbeat_Windows事件日志' },
  http: { collector: 'Packetbeat', icon: 'll-flows_网络流量' },
  file_integrity: { collector: 'Auditbeat', icon: 'll-fileIntegrity_文件完整性监控' },
  flows: { collector: 'Packetbeat', icon: 'll-flows_网络流量' }
} as const;

export type LogCollectType = keyof typeof collectors;

export function getPluginConfig(type: LogCollectType) {
  const { collector, icon } = collectors[type];
  return { collector, collect_type: type, icon };
}

export function getCollectorIcon(type: string, collector: string) {
  const entry = collectors[type as LogCollectType];
  return entry && entry.collector === collector ? entry.icon : 'cc-default_默认';
}
