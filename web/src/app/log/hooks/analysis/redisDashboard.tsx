import { useTranslation } from '@/utils/i18n';
import { logPanel } from './logPanel';

const REDIS_BASE = 'collect_type:"redis" event.dataset:"redis.log"';

export const useRedisDashboard = () => {
  const { t } = useTranslation();

  return {
    name: t('log.analysis.redis.dashboardName'),
    desc: '',
    id: '8',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'redis',
    filters: {},
    other: {},
    view_sets: [
      logPanel(
        { h: 2, w: 3, x: 0, y: 0 },
        { name: t('log.analysis.redis.totalLogCount'), description: t('log.analysis.redis.totalLogCountDesc') },
        { chartType: 'redisKpiCard', displayMaps: { type: 'single', key: '_time', value: 'total_count' } },
        {
          searchQuery: `${REDIS_BASE}`,
          query: `${REDIS_BASE} | stats by (_time:\${_time}) count() as total_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 3, y: 0 },
        { name: t('log.analysis.redis.errCount'), description: t('log.analysis.redis.errCountDesc') },
        {
          chartType: 'redisKpiCard',
          color: '#EF4444',
          displayMaps: { type: 'single', key: '_time', value: 'err_count' }
        },
        {
          searchQuery: `${REDIS_BASE} message:"ERR "`,
          query: `${REDIS_BASE} | stats by (_time:\${_time}) count() if (message:"ERR ") as err_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 6, y: 0 },
        {
          name: t('log.analysis.redis.typeClusterErrors'),
          description: t('log.analysis.redis.typeClusterErrorsDesc')
        },
        {
          chartType: 'redisKpiCard',
          color: '#F97316',
          displayMaps: { type: 'single', key: '_time', value: 'type_err_count' }
        },
        {
          searchQuery: `${REDIS_BASE} (message:"WRONGTYPE " OR message:"CLUSTERDOWN ")`,
          query: `${REDIS_BASE} | stats by (_time:\${_time}) count() if (message:"WRONGTYPE " OR message:"CLUSTERDOWN ") as type_err_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 9, y: 0 },
        { name: t('log.analysis.redis.authFailures'), description: t('log.analysis.redis.authFailuresDesc') },
        {
          chartType: 'redisKpiCard',
          color: '#8B5CF6',
          displayMaps: { type: 'single', key: '_time', value: 'auth_err_count' }
        },
        {
          searchQuery: `${REDIS_BASE} (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed")`,
          query: `${REDIS_BASE} | stats by (_time:\${_time}) count() if (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed") as auth_err_count`
        }
      ),
      logPanel(
        { h: 3, w: 8, x: 0, y: 2 },
        { name: t('log.analysis.redis.logTrend'), description: t('log.analysis.redis.logTrendDesc') },
        {
          chartType: 'redisTrendLine',
          displayMaps: {
            key: '_time',
            totalField: 'total_count',
            errField: 'err_count',
            totalLabel: t('log.analysis.redis.totalLogSeries'),
            errLabel: t('log.analysis.redis.errSeries')
          }
        },
        {
          searchQuery: `${REDIS_BASE}`,
          query: `${REDIS_BASE} | stats by (_time:\${_time}) count() as total_count, count() if (message:"ERR ") as err_count`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 2 },
        {
          name: t('log.analysis.redis.eventTypeDistribution'),
          description: t('log.analysis.redis.eventTypeDistributionDesc')
        },
        { chartType: 'redisDonut' },
        {
          searchQuery: `${REDIS_BASE}`,
          query: `${REDIS_BASE} | stats count() as total_count, count() if (message:"ERR ") as err_count, count() if (message:"WRONGTYPE " OR message:"CLUSTERDOWN ") as type_err_count, count() if (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed") as auth_err_count, count() if (message:"command: ") as cmd_count`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: t('log.analysis.redis.topErrorCases'), description: t('log.analysis.redis.topErrorCasesDesc') },
        { chartType: 'redisInstanceBar', displayMaps: { key: 'err_case', value: 'case_count' } },
        {
          searchQuery: `${REDIS_BASE} message:"case="`,
          query: `${REDIS_BASE} message:"case=" | extract "case=<err_case>" from message | stats by (err_case) count() as case_count | sort by (case_count desc) | limit 10`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 异常节点' },
        { chartType: 'redisInstanceBar', displayMaps: { key: 'node_ip', value: 'err_count' } },
        {
          searchQuery: `${REDIS_BASE} message:"ERR " node_ip:*`,
          query: `${REDIS_BASE} message:"ERR " node_ip:* | stats by (node_ip) count() as err_count | sort by (err_count desc) | limit 10`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 认证失败节点' },
        { chartType: 'redisInstanceBar', displayMaps: { key: 'node_ip', value: 'auth_err_count' } },
        {
          searchQuery: `${REDIS_BASE} (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed") node_ip:*`,
          query: `${REDIS_BASE} node_ip:* | stats by (node_ip) count() if (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed") as auth_err_count | sort by (auth_err_count desc) | limit 10`
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近错误日志', description: t('log.analysis.redis.recentLogsDesc') },
        { chartType: 'redisLogTable' },
        {
          searchQuery: `${REDIS_BASE} message:"ERR "`,
          query: `${REDIS_BASE} message:"ERR " | sort by (_time desc) | limit 30`
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近认证失败日志', description: t('log.analysis.redis.recentLogsDesc') },
        { chartType: 'redisLogTable' },
        {
          searchQuery: `${REDIS_BASE} (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed")`,
          query: `${REDIS_BASE} (message:"WRONGPASS " OR message:"NOAUTH " OR message:"AUTH failed") | sort by (_time desc) | limit 30`
        }
      )
    ]
  };
};
