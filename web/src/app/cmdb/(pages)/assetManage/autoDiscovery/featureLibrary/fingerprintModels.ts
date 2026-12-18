import { useEffect, useState } from 'react';
import { useModelApi } from '@/app/cmdb/api/model';
import { FINGERPRINT_TARGET_TYPE_OPTIONS } from './fingerprintTargets';

interface ModelRow {
  model_id?: string;
  model_name?: string;
  id?: string;
  name?: string;
}

const builtinIds = new Set(FINGERPRINT_TARGET_TYPE_OPTIONS.map((item) => item.value));

export const isBuiltinFingerprintModel = (modelId?: string) => Boolean(modelId && builtinIds.has(modelId));

export const mergeFingerprintModelOptions = (models: ModelRow[] = []) => {
  const options = FINGERPRINT_TARGET_TYPE_OPTIONS.map((item) => ({ ...item }));
  const seen = new Set(options.map((item) => item.value));
  models.forEach((model) => {
    const value = String(model.model_id || model.id || '').trim();
    if (!value || seen.has(value)) return;
    seen.add(value);
    options.push({ value, label: String(model.model_name || model.name || value) });
  });
  return options;
};

export const useFingerprintModelOptions = () => {
  const { getModelList } = useModelApi();
  const [options, setOptions] = useState(FINGERPRINT_TARGET_TYPE_OPTIONS);

  useEffect(() => {
    let cancelled = false;
    getModelList()
      .then((data: ModelRow[] | { items?: ModelRow[]; data?: ModelRow[] }) => {
        const list = Array.isArray(data) ? data : data?.items || data?.data || [];
        if (!cancelled) setOptions(mergeFingerprintModelOptions(list));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [getModelList]);

  return options;
};
