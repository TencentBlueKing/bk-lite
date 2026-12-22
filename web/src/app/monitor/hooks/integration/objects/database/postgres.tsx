import { metricDisplay } from '../../metricDisplay';

export const usePostgresConfig = () => {
  return {
    instance_type: 'postgres',
    dashboardDisplay: metricDisplay([
      { indexId: 'postgresql_numbackends', displayType: 'single', width: '15%' },
      { indexId: 'postgresql_xact_commit_rate', displayType: 'single', width: '15%' },
      { indexId: 'postgresql_blks_read_rate', displayType: 'single', width: '15%' },
      { indexId: 'postgresql_cache_hit_ratio', displayType: 'single', width: '15%' },
      { indexId: 'postgresql_numbackends', displayType: 'lineChart', width: '48%', height: '260px' },
      { indexId: 'postgresql_xact_commit_rate', displayType: 'lineChart', width: '48%', height: '260px' },
      { indexId: 'postgresql_blks_hit_rate', displayType: 'lineChart', width: '48%', height: '260px' },
      { indexId: 'postgresql_blks_read_rate', displayType: 'lineChart', width: '48%', height: '260px' }
    ]),
    groupIds: {},
    collectTypes: {
      'Postgres-Exporter': 'exporter',
      Postgres: 'database',
    },
  };
};
