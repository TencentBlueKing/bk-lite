import { describe, expect, expectTypeOf, it } from 'vitest';
import type { ObjectConfigFactory } from '../configContracts';
import { useOracleConfig } from '../objects/database/oracle';
import { useElasticSearchConfig } from '../objects/database/elasticSearch';
import { useMongoDBConfig } from '../objects/database/mongoDB';
import { useRedisConfig } from '../objects/database/redis';
import { useZookeeperConfig } from '../objects/middleware/zookeeper';
import { useActiveMQConfig } from '../objects/middleware/activeMQ';
import { useNginxConfig } from '../objects/middleware/nginx';
import { useApacheConfig } from '../objects/middleware/apache';
import { useHaproxyConfig } from '../objects/middleware/haproxy';
import { useConsulConfig } from '../objects/middleware/consul';
import { useClickHouseConfig } from '../objects/database/clickHouse';
import { useTomcatConfig } from '../objects/middleware/tomcat';
import { useMinioBkpullConfig } from '../objects/middleware/minio';
import { useRabbitMQConfig } from '../objects/middleware/rabbitMQ';
import { useRocketMQConfig } from '../objects/middleware/rocketmq';
import { useVCenterConfig } from '../objects/vmWare/vCenter';
import { useDockerConfig } from '../objects/containerManagement/docker';
import { useSnmpTrapConfig } from '../objects/other/snmpTrap';
import { useJvmConfig } from '../objects/other/jvm';
import { useTcpConfig } from '../objects/tencentCloud/tcp';
import { useMssqlConfig } from '../objects/database/mssql';
import { useCvmConfig } from '../objects/tencentCloud/cvm';
import { useDataStorageConfig } from '../objects/vmWare/dataStorage';
import { useEsxiConfig } from '../objects/vmWare/esxi';
import { useVmConfig } from '../objects/vmWare/vm';
import { useDb2Config } from '../objects/database/db2';
import { useGreenPlumConfig } from '../objects/database/greenPlum';
import { useOpenGaussConfig } from '../objects/database/openGauss';
import { useGBase8aConfig } from '../objects/database/gBase8a';
import { useVastBaseConfig } from '../objects/database/vastBase';
import { useKingBaseConfig } from '../objects/database/kingBase';
import { useHostConfig } from '../objects/os/host';
import { useProcessConfig } from '../objects/os/process';

const cases: [string, ObjectConfigFactory, string, Record<string, string>][] = [
  ['Oracle', useOracleConfig, 'oracle', { 'Oracle-Exporter': 'exporter' }],
  ['ElasticSearch', useElasticSearchConfig, 'elasticsearch', { 'ElasticSearch-Exporter': 'exporter', 'ElasticSearch': 'database' }],
  ['MongoDB', useMongoDBConfig, 'mongodb', { 'Mongodb-Exporter': 'exporter', 'MongoDB': 'database' }],
  ['Redis', useRedisConfig, 'redis', { 'Redis': 'database' }],
  ['Zookeeper', useZookeeperConfig, 'zookeeper', { 'Zookeeper-Exporter': 'exporter', 'Zookeeper': 'middleware' }],
  ['ActiveMQ', useActiveMQConfig, 'activemq', { 'ActiveMQ-JMX': 'jmx', 'ActiveMQ': 'middleware' }],
  ['Nginx', useNginxConfig, 'nginx', { 'Nginx-Exporter': 'exporter', 'Nginx': 'middleware' }],
  ['Apache', useApacheConfig, 'apache', { 'Apache-Exporter': 'exporter', 'Apache': 'middleware' }],
  ['Haproxy', useHaproxyConfig, 'haproxy', { 'Haproxy': 'middleware' }],
  ['Consul', useConsulConfig, 'consul', { 'Consul': 'middleware' }],
  ['ClickHouse', useClickHouseConfig, 'clickhouse', { 'ClickHouse': 'database', 'ClickHouse-Exporter': 'exporter' }],
  ['Tomcat', useTomcatConfig, 'tomcat', { 'Tomcat-JMX': 'jmx', 'Tomcat': 'middleware' }],
  ['Minio', useMinioBkpullConfig, 'minio', { 'Minio': 'bkpull' }],
  ['RabbitMQ', useRabbitMQConfig, 'rabbitmq', { 'RabbitMQ': 'middleware', 'RabbitMQ-Exporter': 'exporter' }],
  ['RocketMQ', useRocketMQConfig, 'rocketmq', { 'RocketMQ': 'middleware' }],
  ['vCenter', useVCenterConfig, 'vmware', { 'VMWare': 'http' }],
  ['Docker', useDockerConfig, 'docker', { 'Docker': 'docker' }],
  ['SNMP Trap', useSnmpTrapConfig, 'snmp_trap', { 'SNMP Trap': 'trap' }],
  ['JVM', useJvmConfig, 'jvm', { 'JVM': 'jmx' }],
  ['TCP', useTcpConfig, 'qcloud', { 'Tencent Cloud': 'http' }],
  ['MSSQL', useMssqlConfig, 'mssql', { 'MSSQL-Exporter': 'exporter', 'MSSQL': 'database' }],
  ['CVM', useCvmConfig, 'qcloud', { 'Tencent Cloud': 'http' }],
  ['DataStorage', useDataStorageConfig, 'vmware', { 'VMWare': 'http' }],
  ['ESXI', useEsxiConfig, 'vmware', { 'VMWare': 'http' }],
  ['VM', useVmConfig, 'vmware', { 'VMWare': 'http' }],
  ['DB2', useDb2Config, 'db2', { 'DB2-Exporter': 'database' }],
  ['GreenPlum', useGreenPlumConfig, 'greenplum', { 'GreenPlum-Exporter': 'exporter' }],
  ['OpenGauss', useOpenGaussConfig, 'opengauss', { 'OpenGauss-Exporter': 'exporter' }],
  ['GBase8a', useGBase8aConfig, 'gbase8a', { 'GBase8a-Exporter': 'exporter' }],
  ['VastBase', useVastBaseConfig, 'vastbase', { 'VastBase-Exporter': 'exporter' }],
  ['KingBase', useKingBaseConfig, 'kingbase', { 'KingBase-Exporter': 'exporter' }],
];

describe('基础监控对象配置行为基线', () => {
  it('工厂保留采集插件的精确键类型', () => {
    expectTypeOf<keyof ReturnType<typeof useOracleConfig>['collectTypes']>().toEqualTypeOf<'Oracle-Exporter'>();
    expectTypeOf<keyof ReturnType<typeof useHostConfig>['collectTypes']>().toEqualTypeOf<
      'Host' | 'Host Remote' | 'Host AIX Remote' | 'Host FreeBSD Remote' | 'Host HP-UX Remote' | 'Host Solaris Remote'
    >();
  });

  it('主机负载区间和嵌套指标由每次调用独立创建', () => {
    const first = useHostConfig();
    const second = useHostConfig();
    expect(first.dashboardDisplay[1]).toMatchObject({
      indexId: 'load1',
      displayType: 'dashboard',
      sortIndex: 1,
      segments: [
        { value: 1, color: '#27C274' },
        { value: 2, color: '#FF9214' },
        { value: 4, color: '#D97007' },
        { value: 20, color: '#F43B2C' }
      ]
    });
    expect(first.dashboardDisplay[1].segments).not.toBe(second.dashboardDisplay[1].segments);
    expect(first.dashboardDisplay[1].style).not.toBe(second.dashboardDisplay[1].style);
    expect(first.dashboardDisplay[2].displayDimension).not.toBe(second.dashboardDisplay[2].displayDimension);
  });

  it('进程列表分组和默认分组各自独立', () => {
    const first = useProcessConfig();
    const second = useProcessConfig();
    expect(first.groupIds).toEqual({
      list: ['instance_id', 'process_name'],
      default: ['instance_id', 'process_name']
    });
    expect(first.groupIds.list).not.toBe(first.groupIds.default);
    expect(first.groupIds.list).not.toBe(second.groupIds.list);
    expect(first.groupIds.default).not.toBe(second.groupIds.default);
  });

  it.each(cases)('%s 保持原配置、插件拼写和顺序', (_, factory, instance_type, collectTypes) => {
    const config = factory();
    expect(config).toEqual({ instance_type, dashboardDisplay: [], groupIds: {}, collectTypes });
    expect(Object.keys(config.collectTypes ?? {})).toEqual(Object.keys(collectTypes));
  });

  it('每次创建的配置和嵌套字段都独立', () => {
    const configs = cases.flatMap(([, factory]) => [factory(), factory()]);
    expect(new Set(configs).size).toBe(configs.length);
    for (const field of ['dashboardDisplay', 'groupIds', 'collectTypes'] as const) {
      expect(new Set(configs.map((config) => config[field])).size).toBe(configs.length);
    }
  });
});
