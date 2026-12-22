import { useTranslation } from '@/utils/i18n';
import { logPanel } from './logPanel';

const MYSQL_EXTRACT_QUERY_TIME =
  'extract "Query_time: <query_time>  Lock_time:" from message';
const MYSQL_EXTRACT_LOCK_TIME =
  'extract "Lock_time: <lock_time> Rows_sent:" from message';
const MYSQL_EXTRACT_USER = 'extract "# User@Host: <mysql_user>[" from message';

export const useMysqlDashboard = () => {
  const { t } = useTranslation();

  return {
    name: t('log.analysis.mysql.dashboardName'),
    desc: '',
    id: '7',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'mysql',
    filters: {},
    other: {},
    view_sets: [
      logPanel(
        { h: 2, w: 3, x: 0, y: 0 },
        { name: '慢查询总数', description: '周期内慢查询总条数。' },
        { chartType: 'mysqlKpiCard', displayMaps: { type: 'single', key: '_time', value: 'slow_count' } },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.slowlog"',
          query:
            'collect_type:"mysql" event.dataset:"mysql.slowlog" | stats by (_time:${_time}) count() as slow_count'
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 3, y: 0 },
        { name: '平均查询耗时', description: '周期内慢查询平均执行耗时。' },
        { chartType: 'mysqlKpiCard', displayMaps: { type: 'single', key: '_time', value: 'avg_time' } },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.slowlog"',
          query: `collect_type:"mysql" event.dataset:"mysql.slowlog" | ${MYSQL_EXTRACT_QUERY_TIME} | stats by (_time:\${_time}) avg(query_time) as avg_time`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 6, y: 0 },
        { name: '锁等待查询数', description: '锁等待时间 >0 的慢查询数。' },
        {
          chartType: 'mysqlKpiCard',
          color: '#faad14',
          displayMaps: { type: 'single', key: '_time', value: 'lock_count' }
        },
        {
          searchQuery:
            'collect_type:"mysql" event.dataset:"mysql.slowlog" message:"Lock_time:"',
          query: `collect_type:"mysql" event.dataset:"mysql.slowlog" | ${MYSQL_EXTRACT_LOCK_TIME} | stats by (_time:\${_time}) count() if (lock_time:>0) as lock_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 9, y: 0 },
        { name: '错误日志数', description: '周期内 error 日志条数。' },
        {
          chartType: 'mysqlKpiCard',
          color: '#f5222d',
          displayMaps: { type: 'single', key: '_time', value: 'error_count' }
        },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.error"',
          query:
            'collect_type:"mysql" event.dataset:"mysql.error" | stats by (_time:${_time}) count() as error_count'
        }
      ),
      logPanel(
        { h: 3, w: 8, x: 0, y: 2 },
        { name: '慢查询次数与平均耗时趋势' },
        {
          chartType: 'mysqlDualLine',
          displayMaps: {
            type: 'dual',
            key: '_time',
            value: 'slow_count',
            barField: 'slow_count',
            lineField: 'avg_time',
            barLabel: '慢查询次数',
            lineLabel: '平均耗时(s)'
          }
        },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.slowlog"',
          query: `collect_type:"mysql" event.dataset:"mysql.slowlog" | ${MYSQL_EXTRACT_QUERY_TIME} | stats by (_time:\${_time}) count() as slow_count, avg(query_time) as avg_time`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 2 },
        { name: '查询耗时分布' },
        { chartType: 'mysqlDonut', displayMaps: { type: 'single', key: 'bucket', value: 'cnt' } },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.slowlog"',
          query: `collect_type:"mysql" event.dataset:"mysql.slowlog" | ${MYSQL_EXTRACT_QUERY_TIME} | stats count() if (query_time:<0.1) as cnt_lt01, count() if (query_time:>=0.1 query_time:<1) as cnt_01_1, count() if (query_time:>=1 query_time:<10) as cnt_1_10, count() if (query_time:>=10) as cnt_gt10`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 高锁等待用户' },
        { chartType: 'mysqlInstanceBar', displayMaps: { key: 'mysql_user', value: 'lock_count' } },
        {
          searchQuery:
            'collect_type:"mysql" event.dataset:"mysql.slowlog" message:"Lock_time:"',
          query: `collect_type:"mysql" event.dataset:"mysql.slowlog" | ${MYSQL_EXTRACT_LOCK_TIME} | ${MYSQL_EXTRACT_USER} | stats by (mysql_user) count() if (lock_time:>0) as lock_count | sort by (lock_count desc) | limit 10`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 严重慢查询实例' },
        { chartType: 'mysqlInstanceBar', displayMaps: { key: 'node_ip', value: 'slow_count' } },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.slowlog" node_ip:*',
          query: `collect_type:"mysql" event.dataset:"mysql.slowlog" node_ip:* | ${MYSQL_EXTRACT_QUERY_TIME} | stats by (node_ip) count() if (query_time:>=1) as slow_count | sort by (slow_count desc) | limit 10`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 错误码' },
        { chartType: 'mysqlInstanceBar', displayMaps: { key: 'error_code', value: 'err_count' } },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.error" message:"[MY-"',
          query:
            'collect_type:"mysql" event.dataset:"mysql.error" message:"[MY-" | extract "[MY-<error_code>]" from message | stats by (error_code) count() as err_count | sort by (err_count desc) | limit 10'
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近慢查询明细' },
        { chartType: 'mysqlDetailTable', variant: 'slowlog' },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.slowlog"',
          query:
            'collect_type:"mysql" event.dataset:"mysql.slowlog" | sort by (_time desc) | limit 20'
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近错误日志' },
        { chartType: 'mysqlDetailTable', variant: 'errorlog' },
        {
          searchQuery: 'collect_type:"mysql" event.dataset:"mysql.error"',
          query:
            'collect_type:"mysql" event.dataset:"mysql.error" | sort by (_time desc) | limit 20'
        }
      )
    ]
  };
};
