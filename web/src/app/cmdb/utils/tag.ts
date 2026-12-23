import { displayCollectedTag } from '@/utils/collectedTag';
import * as tags from '@/utils/tagValues';

export const { getTagColorByLabel, normalizeTagValues } = tags;

export const getTagDisplayText = (value: unknown): string => {
  const values = normalizeTagValues(value).map((item) => displayCollectedTag(item));
  return values.length ? values.join('，') : '--';
};
