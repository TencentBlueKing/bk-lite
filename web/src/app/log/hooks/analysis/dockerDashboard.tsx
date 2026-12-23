import { useTranslation } from '@/utils/i18n';
import { logMetricCard, logPanel } from './logPanel';
import {
  DOCKER_ERROR_LINE_SEARCH_QUERY,
  DOCKER_ERROR_LINE_STATS_QUERY,
  DOCKER_LOG_VS_ERROR_TREND_QUERY
} from './dockerLogQueries';

export const useDockerDashboard = () => {
  const { t } = useTranslation();

  return {
    name: t('log.analysis.docker.dashboardName'),
    desc: '',
    id: '6',
    category: 'container',
    categoryName: t('log.analysis.category.container'),
    collectTypeName: 'docker',
    filters: {},
    other: {},
    view_sets: [
      // ── Row 1: KPI ×4 (y=0, h=2) ──────────────────────────────────────
      logMetricCard('dockerKpiCard', 0, {
        name: t('log.analysis.docker.totalLogCount'),
        description: t('log.analysis.docker.totalLogCountDesc'),
        icon: 'log',
        metricLabel: t('log.analysis.docker.totalLogCount'),
        field: 'logcount',
        searchQuery: 'collect_type:"docker"',
        query: 'collect_type:"docker" | stats by (_time:${_time}) count() as logcount'
      }),
      logMetricCard('dockerKpiCard', 3, {
        name: t('log.analysis.docker.errorFatalLines'),
        description: t('log.analysis.docker.errorFatalLinesDesc'),
        icon: 'error',
        color: '#f5222d',
        metricLabel: t('log.analysis.docker.errorFatalLines'),
        field: 'errcount',
        searchQuery: DOCKER_ERROR_LINE_SEARCH_QUERY,
        query: DOCKER_ERROR_LINE_STATS_QUERY
      }),
      logMetricCard('dockerKpiCard', 6, {
        name: t('log.analysis.docker.containerCount'),
        description: t('log.analysis.docker.containerCountDesc'),
        icon: 'docker',
        color: '#155AEF',
        metricLabel: t('log.analysis.docker.containerCount'),
        field: 'container_count',
        searchQuery: 'collect_type:"docker"',
        query: 'collect_type:"docker" | stats by (_time:${_time},container_name) count() as cnt | stats by (_time) count() as container_count'
      }),
      logMetricCard('dockerKpiCard', 9, {
        name: t('log.analysis.docker.stderrRatio'),
        description: t('log.analysis.docker.stderrRatioDesc'),
        icon: 'percent',
        color: '#faad14',
        metricLabel: t('log.analysis.docker.stderrRatio'),
        field: 'error_rate',
        searchQuery: 'collect_type:"docker" stream:"stderr"',
        query: 'collect_type:"docker" | stats by (_time:${_time}) count() as total, count() if (stream:="stderr") as errors | math errors / total * 100 as error_rate'
      }),

      // ── Row 2: 趋势图 ×2 (y=2, h=3) ───────────────────────────────────
      logPanel(
        { h: 3, w: 6, x: 0, y: 2 },
        { name: t('log.analysis.docker.logVsErrorTrend'), moved: false, static: false },
        {
          chartType: 'dockerDualLine',
          displayMaps: {
            type: 'dual',
            key: 'logcount',
            value: 'logcount',
            barField: 'logcount',
            lineField: 'errcount',
            barLabel: t('log.analysis.docker.logCount'),
            lineLabel: t('log.analysis.docker.errorCount')
          }
        },
        { searchQuery: 'collect_type:"docker"', query: DOCKER_LOG_VS_ERROR_TREND_QUERY }
      ),
      logPanel(
        { h: 3, w: 6, x: 6, y: 2 },
        { name: t('log.analysis.docker.streamDistribution'), moved: false, static: false },
        {
          chartType: 'dockerDualLine',
          displayMaps: {
            type: 'dual',
            key: 'stdout',
            value: 'stdout',
            barField: 'stdout',
            lineField: 'stderr',
            barLabel: 'stdout',
            lineLabel: 'stderr'
          }
        },
        {
          searchQuery: 'collect_type:"docker"',
          query:
            'collect_type:"docker" | stats by (_time:${_time}) count() if (stream:="stdout") as stdout, count() if (stream:="stderr") as stderr'
        }
      ),

      // ── Row 3: 分布+柱状 ×3 (y=5, h=3) ───────────────────────────────
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: t('log.analysis.docker.severityDistribution'), moved: false, static: false },
        {
          chartType: 'dockerSeverityDonut',
          displayMaps: { type: 'single', key: 'level', value: 'cnt', tooltipField: 'level' }
        },
        {
          searchQuery: 'collect_type:"docker"',
          query:
            'collect_type:"docker" | stats count() as total_count, count() if (message:"ERROR" OR message:"FATAL" OR message:"Error") as error_count, count() if (message:"WARN" OR message:"WARNING" OR message:"DEPRECATION") as warn_count, count() if (message:"INFO" OR message:"LOG:" OR message:" I  ") as info_count, count() if (message:"DEBUG") as debug_count'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 容器错误日志行数', moved: false, static: false },
        {
          chartType: 'dockerBar',
          barColor: '#f5222d',
          displayMaps: {
            type: 'single',
            key: 'container_name',
            value: 'errcount',
            tooltipField: 'container_name'
          }
        },
        {
          searchQuery: 'collect_type:"docker" stream:"stderr"',
          query:
            'collect_type:"docker" stream:"stderr" | stats by (container_name) count() as errcount | sort by (errcount desc) | limit 10'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 服务日志行数', moved: false, static: false },
        {
          chartType: 'dockerBar',
          barColor: '#15B77E',
          displayMaps: {
            type: 'single',
            key: '"label.com.docker.compose.service"',
            value: 'logcount',
            tooltipField: '"label.com.docker.compose.service"'
          }
        },
        {
          searchQuery: 'collect_type:"docker"',
          query:
            'collect_type:"docker" | stats by ("label.com.docker.compose.service") count() as logcount | sort by (logcount desc) | limit 10'
        }
      ),
      // ── Row 4: 镜像柱 + 最近日志表 (y=8, h=3) ───────────────────────
      logPanel(
        { h: 3, w: 6, x: 0, y: 8 },
        { name: 'Top 镜像错误日志行数', moved: false, static: false },
        {
          chartType: 'dockerBar',
          barColor: '#f5222d',
          displayMaps: { type: 'single', key: 'image', value: 'errcount', tooltipField: 'image' }
        },
        {
          searchQuery: 'collect_type:"docker" stream:"stderr"',
          query:
            'collect_type:"docker" stream:"stderr" | stats by (image) count() as errcount | sort by (errcount desc) | limit 10'
        }
      ),
      logPanel(
        { h: 3, w: 6, x: 6, y: 8 },
        { name: t('log.analysis.docker.recentErrorLogs'), moved: false, static: false },
        { chartType: 'dockerLogTail' },
        {
          searchQuery: 'collect_type:"docker" stream:"stderr"',
          query:
            'collect_type:"docker" stream:"stderr" | extract "(?P<level>ERROR|FATAL|WARN|INFO)" from message | sort by (_time desc) | limit 50'
        }
      )
    ]
  };
};
