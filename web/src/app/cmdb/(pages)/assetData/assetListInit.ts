import type { AttrFieldType } from '@/app/cmdb/types/assetManage';
import { resolveListDisplayFieldKeys } from '@/app/cmdb/utils/systemLinkage';

export interface AssetListInitResult {
  loadError: boolean;
  attrList: AttrFieldType[];
  insts: unknown[];
  count: number;
  fieldKeys: string[];
}

const fallbackInstNameAttr = (attrName: string): AttrFieldType => ({
  attr_id: 'inst_name',
  attr_name: attrName,
  attr_type: 'str',
  is_required: true,
  editable: false,
  option: {},
});

export const resolveAssetListInit = ({
  attrResult,
  instResult,
  displayResult,
  fallbackInstName,
}: {
  attrResult: PromiseSettledResult<AttrFieldType[]>;
  instResult: PromiseSettledResult<{ insts: unknown[]; count: number }>;
  displayResult: PromiseSettledResult<{ show_fields?: string[] } | undefined>;
  fallbackInstName: string;
}): AssetListInitResult => {
  if (instResult.status === 'rejected') {
    return { loadError: true, attrList: [], insts: [], count: 0, fieldKeys: [] };
  }

  const attrList = attrResult.status === 'fulfilled'
    ? attrResult.value
    : [fallbackInstNameAttr(fallbackInstName)];
  const savedFields = displayResult.status === 'fulfilled'
    ? displayResult.value?.show_fields
    : undefined;
  const fieldKeys = attrResult.status === 'fulfilled'
    ? resolveListDisplayFieldKeys(savedFields, attrList)
    : ['inst_name'];

  return {
    loadError: false,
    attrList,
    insts: instResult.value.insts,
    count: instResult.value.count,
    fieldKeys,
  };
};
