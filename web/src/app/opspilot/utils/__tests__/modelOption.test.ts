import { getLlmModelOptions } from '@/app/opspilot/utils/modelOption';
import zh from '../../locales/zh.json';

const t = (key: string, fallback: string) => {
  const entry = Object.entries(zh.modelOption).find(([name]) => key === `modelOption.${name}`);
  return entry?.[1] ?? fallback;
};
const active = { id: 1, name: 'keep', enabled: true, vendor_name: 'Provider' };
const models = [
  active,
  { id: 2, name: 'model-off', enabled: false, vendor_enabled: true },
  { id: 3, name: 'vendor-off', enabled: true, vendor_enabled: false },
  { id: 4, name: 'both-off', enabled: false, vendor_enabled: false },
];

describe('getLlmModelOptions', () => {
  it('only lists enabled models and does not duplicate a selected model', () => {
    expect(getLlmModelOptions(models, '1', t, [{ id: 1, name: 'old' }])).toMatchObject([
      { value: 1, title: 'keep (Provider)', disabled: false },
    ]);
  });

  it('shows the bound vendor without making a hidden model selectable', () => {
    const options = getLlmModelOptions(models, 9, t, [{ id: 9, name: 'saved', vendor_name: 'Private', available: true }]);
    expect(options).toMatchObject([
      { value: 1, disabled: false },
      { value: 9, disabled: true, title: 'saved (Private)' },
    ]);
    expect(getLlmModelOptions(models, 1, t, [{ id: 9, name: 'saved', vendor_name: 'Private' }])).toHaveLength(1);
  });

  it('keeps the vendor name when only the detail reports a disabled binding', () => {
    const hints = [{ id: 9, name: 'saved', vendor_name: 'Private', available: false }];
    expect(getLlmModelOptions([], 9, t, hints)).toMatchObject([
      { value: 9, disabled: true, title: 'saved (Private)（已停用）' },
    ]);
  });

  it('only marks explicitly disabled bindings and skips duplicates and the none option', () => {
    expect(getLlmModelOptions(models, [0, '2', 2, 3], t)).toMatchObject([
      { value: 1, disabled: false },
      { value: 2, disabled: true, title: 'model-off（已停用）' },
      { value: 3, disabled: true, title: 'vendor-off（已停用）' },
    ]);
  });

  it('does not infer organization access before a successful response', () => {
    const hints = [{ id: 9, name: 'saved' }];
    expect(getLlmModelOptions(undefined, 9, t, hints)[0].title).toBe('saved');
    expect(getLlmModelOptions(null, 9, t, hints)[0].title).toBe('saved（模型列表加载失败）');
  });
});
