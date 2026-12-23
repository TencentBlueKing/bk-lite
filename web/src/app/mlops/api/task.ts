import useApiClient from '@/utils/request';
import { TRAINJOB_MAP } from '@/app/mlops/constants';
import type {
  DatasetType,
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

    // 新建异常检测训练任务
    addAnomalyTrainTask: async (params: CreateTrainJobParams): Promise<TrainJob> =>
      await post(`/mlops/anomaly_detection_train_jobs/`, params),

    // 新建日志聚类训练任务
    addLogClusteringTrainTask: async (params: CreateTrainJobParams): Promise<TrainJob> =>
      await post(`/mlops/log_clustering_train_jobs/`, params),

    // 新建时序预测训练任务
    addTimeSeriesTrainTask: async (params: CreateTrainJobParams): Promise<TrainJob> =>
      await post(`/mlops/timeseries_predict_train_jobs/`, params),

    // 新建分类任务训练任务
    addClassificationTrainTask: async (params: CreateTrainJobParams): Promise<TrainJob> =>
      await post(`/mlops/classification_train_jobs`, params),

    // 新建图片分类训练任务
    addImageClassificationTrainTask: async (params: CreateTrainJobParams): Promise<TrainJob> =>
      await post(`/mlops/image_classification_train_jobs/`, params),

    // 新建目标检测训练任务
    addObjectDetectionTrainTask: async (params: CreateTrainJobParams): Promise<TrainJob> =>
      await post(`/mlops/object_detection_train_jobs/`, params),

    // 启动训练
    startTrainTask: async (id: number | string, key: DatasetType) =>
      await post(`/mlops/${TRAINJOB_MAP[key]}/${id}/train/`),

    // 停止训练
    stopTrainTask: async (id: number | string, key: DatasetType) =>
      await post(`/mlops/${TRAINJOB_MAP[key]}/${id}/stop/`),

    // 编辑异常检测训练任务
    updateAnomalyTrainTask: async (id: string, params: UpdateTrainJobParams): Promise<TrainJob> =>
      await patch(`/mlops/anomaly_detection_train_jobs/${id}/`, params),

    // 编辑日志聚类训练任务
    updateLogClusteringTrainTask: async (id: string, params: UpdateTrainJobParams): Promise<TrainJob> =>
      await patch(`/mlops/log_clustering_train_jobs/${id}/`, params),

    // 编辑时序预测训练任务
    updateTimeSeriesTrainTask: async (id: string, params: UpdateTrainJobParams): Promise<TrainJob> =>
      await patch(`/mlops/timeseries_predict_train_jobs/${id}/`, params),

    // 编辑分类任务训练任务
    updateClassificationTrainTask: async (id: string, params: UpdateTrainJobParams): Promise<TrainJob> =>
      await patch(`/mlops/classification_train_jobs/${id}/`, params),

    // 编辑图片分类训练任务
    updateImageClassificationTrainTask: async (id: string, params: UpdateTrainJobParams): Promise<TrainJob> =>
      await patch(`/mlops/image_classification_train_jobs/${id}/`, params),

    // 编辑目标检测训练任务
    updateObjectDetectionTrainTask: async (id: string, params: UpdateTrainJobParams): Promise<TrainJob> =>
      await patch(`/mlops/object_detection_train_jobs/${id}/`, params),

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
