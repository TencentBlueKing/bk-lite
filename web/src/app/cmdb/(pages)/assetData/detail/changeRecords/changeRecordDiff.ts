import { compareFieldValues } from './tableDiff';
import type {
  ChangeRecordAttribute,
  ChangeRecordDiffRow,
  ChangeRecordDiffSource,
} from './changeRecordTypes';

export type {
  ChangeRecordAttribute,
  ChangeRecordAttributeSnapshot,
  ChangeRecordDiffRow,
  ChangeRecordDiffSource,
  TableCellDiff,
  TableColumn,
  TableFieldDiff,
  TableRowDiff,
  TableRowDiffStatus,
} from './changeRecordTypes';

export const buildChangeRecordDiffRows = (
  selectedRecord: ChangeRecordDiffSource | null,
  currentInstance: Record<string, unknown>,
  attrFieldMap: Record<string, ChangeRecordAttribute>
): ChangeRecordDiffRow[] => {
  if (!selectedRecord || selectedRecord.label !== 'instance') return [];

  const beforeData = selectedRecord.before_data || {};
  const afterData = selectedRecord.after_data || {};
  const keys = Array.from(
    new Set([...Object.keys(afterData), ...Object.keys(beforeData)])
  ).filter((key) => !key.startsWith('_'));

  return keys.map((key) => {
    const snapshotAttribute = selectedRecord.attribute_snapshot?.attributes?.[key];
    const configuredAttribute: ChangeRecordAttribute | undefined = snapshotAttribute
      ? {
        attr_name: snapshotAttribute.attr_name,
        attr_type: snapshotAttribute.attr_type,
        option: snapshotAttribute.columns,
      }
      : attrFieldMap[key];
    const values = compareFieldValues(
      beforeData[key],
      afterData[key],
      currentInstance[key],
      configuredAttribute
    );
    return {
      attrId: key,
      attr: configuredAttribute?.attr_name || key,
      kind: values.table ? 'table' : 'scalar',
      ...values,
    };
  });
};
