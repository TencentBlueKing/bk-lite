import useApiClient from '@/utils/request';
import { TRAINJOB_MAP, SERVING_MAP } from '@/app/mlops/constants';
import type {
  DatasetType,
  ServingParams,
  AnomalyDetectionReasonParams,
  TimeseriesPredictReasonParams,
  LogClusteringReasonParams,
  ClassificationReasonParams,
  ImageClassificationReasonParams,
  ObjectDetectionReasonParams
} from '@/app/mlops/types';
import { buildTimeseriesPredictRequest } from '@/app/mlops/api/timeseriesPredictRequest';

const useMlopsModelReleaseApi = () => {
  const {
    get,
    post,
    del,
    patch
  } = useApiClient();

  return {
    // 查询模型版本列表
    getModelVersionList: async (id: number, key: DatasetType) =>
      await get(`mlops/${TRAINJOB_MAP[key]}/${id}/model_versions`),

    // 获取能力发布列表
    getServingList: async ({
      key,
      page,
      page_size,
      name,
    }: {
      key: DatasetType,
      page?: number,
      page_size?: number,
      name?: string
    }) => {
      const params = new URLSearchParams();
      if (page) params.append('page', String(page));
      if (page_size) params.append('page_size', String(page_size));
      if (name) params.append('name', name);
      return await get(`/mlops/${SERVING_MAP[key]}/?${params.toString()}`)
    },

    // 查询单个能力
    getOneServingInfo: async (id: number, key: DatasetType) => await get(`/mlops/${SERVING_MAP[key]}/${id}/`),

    addServing: async (key: DatasetType, params: ServingParams) =>
      await post(`/mlops/${SERVING_MAP[key]}/`, params),

    updateServing: async (key: DatasetType, id: number, params: Partial<ServingParams>) =>
      await patch(`/mlops/${SERVING_MAP[key]}/${id}/`, params),

    // 异常检测推理
    anomalyDetectionReason: async (servingId: number, params: AnomalyDetectionReasonParams) =>
      await post(`/mlops/anomaly_detection_servings/${servingId}/predict/`, params),

    // 时序预测推理
    timeseriesPredictReason: async (servingId: number, params: TimeseriesPredictReasonParams) => {
      const request = buildTimeseriesPredictRequest(servingId, params);
      return await post(request.url, request.data, request.config);
    },

    // 日志聚类推理
    logClusteringReason: async (servingId: number, params: LogClusteringReasonParams) =>
      await post(`/mlops/log_clustering_servings/${servingId}/predict/`, params),

    // 分类任务推理
    classificationReason: async (servingId: number, params: ClassificationReasonParams) =>
      await post(`/mlops/classification_servings/${servingId}/predict/`, params),

    // 图片分类推理
    imageClassificationReason: async (servingId: number, params: ImageClassificationReasonParams) =>
      await post(`/mlops/image_classification_servings/${servingId}/predict/`, params),

    // 目标检测推理
    objectDetectionReason: async (servingId: number, params: ObjectDetectionReasonParams) =>
      await post(`/mlops/object_detection_servings/${servingId}/predict/`, params),

    // 删除能力发布
    deleteServing: async (id: number, key: DatasetType) => await del(`/mlops/${SERVING_MAP[key]}/${id}/`),

    // 启动服务容器
    startServingContainer: async (id: number, key: DatasetType) =>
      await post(`/mlops/${SERVING_MAP[key]}/${id}/start`),

    // 停止服务容器
    stopServingContainer: async (id: number, key: DatasetType) =>
      await post(`/mlops/${SERVING_MAP[key]}/${id}/stop`)
  };
};

export default useMlopsModelReleaseApi;
