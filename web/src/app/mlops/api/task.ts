import { bindPost, bindUpdate } from '@/utils/bindRequest';
import useApiClient from '@/utils/request';
import { TRAINJOB_MAP } from '@/app/mlops/constants';
import { DatasetType } from '@/app/mlops/types';
import type {
  DatasetRelease,
  TrainJob,
  CreateTrainJobParams,
  UpdateTrainJobParams
} from '@/app/mlops/types';


const useMlopsTaskApi = () => {
  const {
    get,
    post,
    // put,
    del,
    patch
  } = useApiClient();

  const trainTask = (type: DatasetType) => {
    const base = `/mlops/${TRAINJOB_MAP[type]}`;
    return {
      // 文本分类创建接口沿用无尾斜线地址。
      create: bindPost<CreateTrainJobParams, TrainJob>(post, type === DatasetType.CLASSIFICATION ? base : `${base}/`),
      update: bindUpdate<string, UpdateTrainJobParams, TrainJob>(patch, `${base}/`),
    };
  };
  const anomaly = trainTask(DatasetType.ANOMALY_DETECTION);
  const logClustering = trainTask(DatasetType.LOG_CLUSTERING);
  const timeSeries = trainTask(DatasetType.TIMESERIES_PREDICT);
  const classification = trainTask(DatasetType.CLASSIFICATION);
  const image = trainTask(DatasetType.IMAGE_CLASSIFICATION);
  const detection = trainTask(DatasetType.OBJECT_DETECTION);

  return {
    // 获取训练任务列表
    getTrainJobList: async ({
      key,
      name = '',
      page = 1,
      page_size = -1
    }: {
      key: DatasetType,
      name?: string,
      page?: number,
      page_size?: number
    }) =>
      await get(`/mlops/${TRAINJOB_MAP[key]}/?name=${name}&page=${page}&page_size=${page_size}`),

    // 查询指定的训练任务
    getOneTrainJobInfo: async (id: number | string, key: DatasetType) =>
      await get(`/mlops/${TRAINJOB_MAP[key]}/${id}`),

    // 获取训练状态数据
    getTrainTaskState: async ({
      id,
      activeTap,
      page = 1,
      page_size = 10
    }: {
      id: number,
      activeTap: string,
      page?: number,
      page_size?: number
    }) =>
      await get(`/mlops/${TRAINJOB_MAP[activeTap]}/${id}/runs_data_list/?page=${page}&page_size=${page_size}`),

    // 获取状态指标
    getTrainTaskMetrics: async (trainJobId: number | string, runId: string, activeTap: string) =>
      await get(`/mlops/${TRAINJOB_MAP[activeTap]}/${trainJobId}/runs/${runId}/metrics_list`),

    // 获取具体指标信息
    getTrainTaskMetricsDetail: async (
      trainJobId: number | string,
      runId: string,
      metrics_name: string,
      activeTap: string
    ) =>
      await get(`/mlops/${TRAINJOB_MAP[activeTap]}/${trainJobId}/runs/${runId}/metrics_history/${metrics_name}`),

    // 获取指定数据集版本信息
    getDatasetReleaseByID: async (key: DatasetType, id: number | string): Promise<DatasetRelease> =>
      await get(`/mlops/${key}_dataset_releases/${id}/`),

    // 获取时间序列模型文件URL
    getTimeseriesPredictModelURL: async (trainJobId: number | string, runId: string) =>
      await get(`/mlops/timeseries_predict_train_jobs/${trainJobId}/runs/${runId}/download_model/`),

    addAnomalyTrainTask: anomaly.create,
    addLogClusteringTrainTask: logClustering.create,
    addTimeSeriesTrainTask: timeSeries.create,
    addClassificationTrainTask: classification.create,
    addImageClassificationTrainTask: image.create,
    addObjectDetectionTrainTask: detection.create,

    // 启动训练
    startTrainTask: async (id: number | string, key: DatasetType) =>
      await post(`/mlops/${TRAINJOB_MAP[key]}/${id}/train/`),

    // 停止训练
    stopTrainTask: async (id: number | string, key: DatasetType) =>
      await post(`/mlops/${TRAINJOB_MAP[key]}/${id}/stop/`),

    updateAnomalyTrainTask: anomaly.update,
    updateLogClusteringTrainTask: logClustering.update,
    updateTimeSeriesTrainTask: timeSeries.update,
    updateClassificationTrainTask: classification.update,
    updateImageClassificationTrainTask: image.update,
    updateObjectDetectionTrainTask: detection.update,

    // 删除训练任务
    deleteTrainTask: async (id: string, key: DatasetType) => await del(`/mlops/${TRAINJOB_MAP[key]}/${id}/`),

    // 删除单条训练运行记录
    deleteTrainRun: async (trainJobId: string | number, runId: string, key: DatasetType) =>
      await del(`/mlops/${TRAINJOB_MAP[key]}/${trainJobId}/runs/${runId}/`),

    // 创建数据集版本发布（标准方式，从数据集管理页面）
    createDatasetRelease: async (
      key: DatasetType,
      params: {
        dataset: number;
        version: string;
        name?: string;
        description?: string;
        train_file_id: number;
        val_file_id: number;
        test_file_id: number;
      }
    ) => await post(`/mlops/${key}_dataset_releases/`, params),

    // 获取数据集版本列表
    getDatasetReleases: async (
      key: DatasetType,
      params?: { dataset?: number; page?: number; page_size?: number }
    ) => await get(`/mlops/${key}_dataset_releases/`, { params }),

    // 归档数据集版本
    archiveDatasetRelease: async (key: DatasetType, id: string) =>
      await post(`/mlops/${key}_dataset_releases/${id}/archive/`),

    // 已归档数据集版本恢复发布
    unarchiveDatasetRelease: async (key: DatasetType, id: string) =>
      await post(`/mlops/${key}_dataset_releases/${id}/unarchive/`),

    // 删除数据集版本
    deleteDatasetRelease: async (key: DatasetType, id: string) =>
      await del(`/mlops/${key}_dataset_releases/${id}/`)
  }

};

export default useMlopsTaskApi;
