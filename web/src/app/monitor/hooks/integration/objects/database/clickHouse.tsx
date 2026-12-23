import { basicObjectConfig } from '../basicObjectConfig';

export const useClickHouseConfig = basicObjectConfig('clickhouse', {
  ClickHouse: 'database',
  'ClickHouse-Exporter': 'exporter',
});
