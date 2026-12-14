import type { ScopeHintLine } from '../../host/layered/alert-event-hint';

type CopyValues = Record<string, string | number>;
type Translate = (id: string, defaultMessage?: string, values?: CopyValues) => string;

const textId = (suffix: string) => `monitor.dashboards.text.${suffix}`;

export const DOCKER_COPY = {
  tabOverview: [textId('dockerCategoryTabOverview'), '概览'],
  tabCpuMemory: [textId('dockerCategoryTabCpuMemory'), 'CPU 与内存'],
  tabNetworkDisk: [textId('dockerCategoryTabNetworkDisk'), '网络与磁盘'],
  tabContainers: [textId('dockerCategoryTabContainers'), '容器清单'],
  viewCpuMemory: [textId('dockerCategoryViewCpuMemory'), '查看 CPU 与内存'],
  alertDrawerTitle: [textId('dockerCategoryAlertDrawerTitle'), '告警'],
  alertEmptyHint: [textId('dockerCategoryAlertEmptyHint'), '该实例在所选时间范围内没有告警'],
  unreportedStopped: [textId('dockerUnreportedStopped'), '另有 {count} 个已停止容器未上报明细']
} as const;

export type DockerCopyKey = keyof typeof DOCKER_COPY;

export const dockerText = (t: Translate, key: DockerCopyKey): string => {
  const [id, fallback] = DOCKER_COPY[key];
  return t(id, fallback);
};

const line = (lead: string, body: string): ScopeHintLine => ({ lead, body });

export const DOCKER_HINTS = {
  running: [line('运行中的容器', '这台主机上正在运行的容器数量。')],
  stopped: [line('已停止的容器', '这台主机上没有在运行、也没有暂停的容器数量，包括已退出、已创建但未启动的容器。')],
  total: [line('容器总数', '这台主机上全部容器的数量，运行、暂停、停止的都算在内。')],
  alerts: [line('告警数量', '按顶栏所选时间范围统计，已恢复和未恢复的告警都算在内。')],
  cpuFocus: [line('CPU 最高的容器', '当前 CPU 占用最高的运行中容器。')],
  memFocus: [line('内存使用率最高的容器', '当前内存使用率最高的运行中容器，以及它实际占用的内存。')],
  counts: [
    line('运行与停止容器数', '运行中、已停止容器数量的走势。'),
    line('运行数下降', '运行数突然减少，说明有容器退出了。')
  ],
  traffic: [line('网络收发', '所有运行中容器每秒接收、发送的网络数据量相加。')],
  cpu: [
    line('容器 CPU 占用率趋势', '各容器占用的 CPU。按单核计，占满多个核时可以超过 100%。'),
    line('图上的线', '默认画当前时间窗里最新读数最高的 5 个容器。单击右侧任意一行只看该容器，再点同一行或「恢复默认 Top5」退出。行内图钉选定要一起对比的容器，最多 8 个；没有图钉时仍是默认这 5 个。')
  ],
  memPercent: [
    line('内存使用率排行', '各容器已用内存占它可用上限的比例，从高到低。'),
    line('没有单独限制', '没有单独限制内存的容器，以 Docker 可用的全部内存为上限。'),
    line('图上的线', '默认画最新读数最高的 5 个容器。单击右侧任意一行只看该容器，再点同一行或「恢复默认 Top5」退出。行内图钉选定要一起对比的容器，最多 8 个；没有图钉时仍是默认这 5 个。')
  ],
  memBytes: [
    line('内存使用量排行', '各容器当前实际占用的内存，从大到小。'),
    line('图上的线', '默认画最新读数最高的 5 个容器。单击右侧任意一行只看该容器，再点同一行或「恢复默认 Top5」退出。行内图钉选定要一起对比的容器，最多 8 个；没有图钉时仍是默认这 5 个。')
  ],
  netRank: [
    line('网络收发排行', '各容器当前每秒接收、发送的网络数据量，按两者之和从大到小。'),
    line('图上的线', '默认画合计最高的 5 个容器。单击右侧任意一行只看该容器，再点同一行或「恢复默认 Top5」退出。行内图钉选定要一起对比的容器，最多 8 个；没有图钉时仍是默认这 5 个。')
  ],
  diskRank: [
    line('磁盘读写排行', '各容器当前每秒从磁盘读取、写入的数据量，按两者之和从大到小。'),
    line('图上的线', '默认画合计最高的 5 个容器。单击右侧任意一行只看该容器，再点同一行或「恢复默认 Top5」退出。行内图钉选定要一起对比的容器，最多 8 个；没有图钉时仍是默认这 5 个。')
  ],
  inventory: [line('容器清单', '这台主机上的容器，包含已停止和暂停的。没有资源读数的格子留空。采集器尚未上报明细时，底部说明还有多少已停止容器。')],
  restart: [line('重启次数', '该容器自创建以来累计重启的次数。')]
} as const;
