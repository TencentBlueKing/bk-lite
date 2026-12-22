export { buildCollectNeedUpdateAssetUrl } from '@/app/module-link/monitorAssetLink';

/** 粗粒度版本比较：current < target 为升级；> 为降级；相等或无法解析为对齐。 */
export const comparePackVersions = (
  current?: string | null,
  target?: string | null
): 'upgrade' | 'downgrade' | 'align' => {
  const parse = (value?: string | null): number[] | null => {
    const raw = String(value || '')
      .trim()
      .replace(/^[vV]/, '');
    if (!raw) return null;
    const parts = raw.split('.').slice(0, 3).map((part) => {
      const matched = part.match(/^\d+/);
      return matched ? Number(matched[0]) : NaN;
    });
    if (parts.some((part) => Number.isNaN(part))) return null;
    while (parts.length < 3) parts.push(0);
    return parts;
  };
  const left = parse(current);
  const right = parse(target);
  if (!left || !right) return 'align';
  for (let index = 0; index < 3; index += 1) {
    if (left[index] < right[index]) return 'upgrade';
    if (left[index] > right[index]) return 'downgrade';
  }
  return 'align';
};
