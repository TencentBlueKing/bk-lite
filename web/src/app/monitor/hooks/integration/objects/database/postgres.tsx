import { metricObject, metricTiles } from '../../metricDisplay';

export const usePostgresConfig = () => metricObject('postgres', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'postgresql_numbackends',
    'postgresql_xact_commit_rate',
    'postgresql_blks_read_rate',
    'postgresql_cache_hit_ratio'
  ),
  ...metricTiles(
    { displayType: 'lineChart', width: '48%', height: '260px' },
    'postgresql_numbackends',
    'postgresql_xact_commit_rate',
    'postgresql_blks_hit_rate',
    'postgresql_blks_read_rate'
  )
], { 'Postgres-Exporter': 'exporter', Postgres: 'database' });
