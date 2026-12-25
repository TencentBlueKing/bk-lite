import type { MongoMetricConfig } from './types';
import { display, formulaMetric, palette, rateMetric, rawMetric } from '../common/metric-config';

/**
 * 专业盘新增查询。传统盘 config.ts 不改。
 * 断言和游标超时在传统盘是累计值；专业盘按时间窗 increase，单位是次。
 */
export const MONGODB_PRO_QUERIES: MongoMetricConfig[] = [
  rateMetric('mongodb_total_docs_scanned_rate', '文档扫描频率',
    display('cps', palette.teal, '每秒扫描的文档数。')
  ),
  rateMetric('mongodb_document_inserted_rate', '文档插入',
    display('cps', palette.blue, '每秒插入的文档数。')
  ),
  rateMetric('mongodb_document_updated_rate', '文档更新',
    display('cps', palette.apricot, '每秒更新的文档数。')
  ),
  rateMetric('mongodb_document_deleted_rate', '文档删除',
    display('cps', palette.red, '每秒删除的文档数。')
  ),
  formulaMetric('mongodb_assert_user', '用户断言次数',
    display('counts', palette.red, '当前时间范围内发生的用户断言次数。'),
    'increase(mongodb_assert_user{__$labels__}[__$window__])'
  ),
  formulaMetric('mongodb_cursor_timed_out_count', '游标超时次数',
    display('counts', palette.gold, '当前时间范围内游标超时的次数。'),
    'increase(mongodb_cursor_timed_out_count{__$labels__}[__$window__])'
  ),
  rawMetric('mongodb_repl_lag', '复制延迟',
    display('s', palette.apricot, '本实例落后主库的时间。主库自己通常是 0 秒。')
  ),
  rawMetric('mongodb_repl_oplog_window_sec', 'oplog 窗口',
    display('s', palette.teal, '操作日志还能覆盖的时长。')
  ),
  rawMetric('mongodb_repl_state', '副本状态',
    display('none', palette.blue, '本实例在副本集中的状态。')
  ),
  rawMetric('mongodb_repl_member_health', '成员健康',
    display('none', palette.green, '本实例在副本集中是否正常。')
  ),
  rawMetric('mongodb_member_status', '成员角色标记',
    display('none', palette.violet, '本实例上报的副本角色。有读数才表示已上报。')
  )
];
