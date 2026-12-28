import { Select } from 'antd';

export function cloudRegionOptions(regions: ReadonlyArray<{ proxy_id: string; proxy_name: string }>) {
  return regions.map(({ proxy_id, proxy_name }) => (
    <Select.Option key={String(proxy_id)} value={Number(proxy_id)}>
      {proxy_name}
    </Select.Option>
  ));
}
