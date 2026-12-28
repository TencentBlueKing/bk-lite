import useApiClient from "@/utils/request";
import { DATASET_MAP, TRAINDATA_MAP } from "@/app/mlops/constants";
import type {
  DatasetType,
  BaseTrainDataUpdateParams,
  AnomalyTrainDataUpdateParams,
  ObjectDetectionTrainDataUpdateParams,
  ImageClassificationTrainDataUpdateParams
} from "../types";

const useMlopsManageApi = () => {
  const {
    get,
    post,
    put,
    del,
    patch
  } = useApiClient();

  return {
    // 获取数据集列表
    getDatasetsList: async ({
      key,
      page = 1,
      page_size = -1
    }: {
      key: DatasetType,
      page?: number,
      page_size?: number
    }) => await get(`/mlops/${DATASET_MAP[key]}/?page=${page}&page_size=${page_size}`),

    // 获取指定数据集详情
    getOneDatasetInfo: async (id: number, key: DatasetType) => await get(`/mlops/${DATASET_MAP[key]}/${id}/`),

    // 查询指定数据集下的样本列表
    getTrainDataByDataset: async (
      {
        key,
        name = '',
        dataset,
        page = 1,
        page_size = -1
      }: {
        key: DatasetType,
        name?: string;
        dataset?: string | number;
        page?: number;
        page_size?: number;
      }
    ) =>
      await get(`/mlops/${TRAINDATA_MAP[key]}/?dataset=${dataset}&name=${name}&page=${page}&page_size=${page_size}`),

    // 获取指定样本的详情
    getTrainDataInfo: async (id: number | string, key: DatasetType,include_train_data?: boolean, include_metadata?: boolean) =>
      await get(`/mlops/${TRAINDATA_MAP[key]}/${id}?include_train_data=${include_train_data}&include_metadata=${include_metadata}`),


    // 新增数据集
    addDataset: async (key: DatasetType, params: {
      name: string;
      description: string;
      team: number[];
    }) => await post(`/mlops/${DATASET_MAP[key]}/`, params),

    // 新增异常数据检测集样本
    addAnomalyTrainData: async (params: FormData) =>
      await post(`/mlops/anomaly_detection_train_data`, params, {
        headers: {
          "Content-Type": 'multipart/form-data'
        }
      }),

    // 新增日志聚类数据集样本文件
    addLogClusteringTrainData: async (params: FormData) =>
      await post(`/mlops/log_clustering_train_data`, params, {
        headers: {
          "Content-Type": 'multipart/form-data'
        }
      }),

    // 新增时序预测样本文件
    addTimeSeriesPredictTrainData: async (params: FormData) =>
      await post(`/mlops/timeseries_predict_train_data`, params, {
        headers: {
          "Content-Type": 'multipart/form-data'
        }
      }),

    // 新增分类任务样本文件
    addClassificationTrainData: async (params: FormData) =>
      await post(`/mlops/classification_train_data`, params, {
        headers: {
          "Content-Type": 'multipart/form-data'
        }
      }),

    // 新增目标检测任务样本文件
    addObjectDetectionTrainData: async (params: FormData) =>
      await post(`/mlops/object_detection_train_data`, params, {
        headers: {
          'Content-Type': 'multipart/form-data'
        }
      }),

    // 新增图片分类任务样本文件
    addImageClassificationTrainData: async (params: FormData) =>
      await post(`/mlops/image_classification_train_data`, params, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      }),

    // 更新数据集
    updateDataset: async (id: number, key: DatasetType, params: {
      name: string;
      description: string;
      team: number[];
    }) => await put(`/mlops/${DATASET_MAP[key]}/${id}`, params),

    // 更新日志聚类数据集样本文件
    updateLogClusteringTrainData: async (
      id: string,
      params: BaseTrainDataUpdateParams & { train_data?: unknown[] }
    ) => await patch(`/mlops/log_clustering_train_data/${id}/`, params),

    // 更新时序预测数据集样本文件
    updateTimeSeriesPredictTrainData: async (id: string, params: {
      is_train_data?: boolean,
      is_val_data?: boolean,
      is_test_data?: boolean
    }) =>
      await patch(`/mlops/timeseries_predict_train_data/${id}/`, params),

    // 更新分类任务数据集样本文件
    updateClassificationTrainData: async (id: string, params: {
      is_train_data?: boolean,
      is_val_data?: boolean,
      is_test_data?: boolean
    }) => await patch(`/mlops/classification_train_data/${id}`, params),

    // 更新图片分类任务数据集样本文件
    updateImageClassificationTrainData: async (
      id: string,
      params: ImageClassificationTrainDataUpdateParams | FormData
    ) =>
      await patch(`/mlops/image_classification_train_data/${id}`, params,
        {
          headers: {
            'Content-Type': 'multipart/form-data',
          },
        }
      ),

    // 更新目标检测任务数据集样本文件
    updateObjectDetectionTrainData: async (
      id: string,
      params: ObjectDetectionTrainDataUpdateParams | FormData
    ) =>
      await patch(`/mlops/object_detection_train_data/${id}`, params,
        {
          headers: {
            'Content-Type': 'multipart/form-data',
          },
        }
      ),

    // 更新异常检测数据集样本文件
    updateAnomalyTrainDataFile: async (
      id: string,
      params: AnomalyTrainDataUpdateParams | FormData
    ) =>
      await patch(`/mlops/anomaly_detection_train_data/${id}/`, params, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      }),

    // 通用更新训练数据（用于 detail 场景的 is_train_data / is_val_data / is_test_data 更新）
    updateTrainData: async (id: string, datasetType: DatasetType, params: BaseTrainDataUpdateParams) =>
      await patch(`/mlops/${TRAINDATA_MAP[datasetType]}/${id}/`, params),

    // 删除数据集
    deleteDataset: async (id: number, key: DatasetType) => await del(`/mlops/${DATASET_MAP[key]}/${id}`),

    // 删除训练样本文件
    deleteTrainDataFile: async (id: number, key: DatasetType) =>
      await del(`/mlops/${TRAINDATA_MAP[key]}/${id}/`),
  }
};

export default useMlopsManageApi;
