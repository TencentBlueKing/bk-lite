"use client";

import React, { useImperativeHandle } from "react";
import { useSourceRows } from "./useSourceRows";
import dayjs, { Dayjs } from "dayjs";
import { Button, DatePicker, Input, Select, Switch, message } from "antd";
import { MinusCircleOutlined, PlusCircleOutlined } from "@ant-design/icons";
import CustomTable from "@/components/custom-table";
import CompactEmptyState from "@/components/compact-empty-state";
import TimeSelector from "@/components/time-selector";
import DateRangeSelector from "@/app/ops-analysis/components/dateRangeSelector";
import { useTranslation } from "@/utils/i18n";
import { formatOpsRequestTime } from "@/app/ops-analysis/utils/dateTime";
import { isValidRequiredParamValue, requiredParamsMessage } from "@/app/ops-analysis/utils/requiredParams";
import {
  isBindableDataSourceParamType,
} from "@/app/ops-analysis/utils/dataSourceParamContract";
import type {
  DataSourceParamFilterType,
  DataSourceSourceType,
  ParamItem,
} from "@/app/ops-analysis/types/dataSource";
import {
  DEFAULT_DATE_RANGE_VALUE,
  type DateRangeValue,
} from "@/app/ops-analysis/types/dateRange";
import { createDefaultParam, SOURCE_TYPE_PROMETHEUS, validateParams } from "./operateModalUtils";

export interface ParamTableRef {
  validate: () => boolean;
  clearValidation: () => void;
}

interface ParamTableProps {
  params: ParamItem[];
  onChange: (params: ParamItem[]) => void;
  readOnly?: boolean;
  sourceType?: DataSourceSourceType;
  allowedTypes?: string[];
}

const FormTimeSelector: React.FC<{
  value?: any;
  onChange?: (value: any) => void;
  disabled?: boolean;
}> = ({ value, onChange, disabled = false }) => {
  const [selectValue, setSelectValue] = React.useState(10080);
  const [rangeValue, setRangeValue] = React.useState<any>(null);

  React.useEffect(() => {
    if (value !== undefined) {
      if (Array.isArray(value)) {
        setSelectValue(0);
        setRangeValue(value);
      } else {
        setSelectValue(value);
        setRangeValue(null);
      }
    } else {
      onChange?.(10080);
    }
  }, [value, onChange]);

  const handleChange = (range: number[], originValue: number | null) => {
    if (originValue === 0) {
      setSelectValue(0);
      setRangeValue(range);
      onChange?.(range);
    } else if (originValue !== null) {
      setSelectValue(originValue);
      setRangeValue(null);
      onChange?.(originValue);
    }
  };

  const formatRangeValue = (value: any): [dayjs.Dayjs, dayjs.Dayjs] | null => {
    if (Array.isArray(value) && value.length === 2) {
      return [dayjs(value[0]), dayjs(value[1])];
    }
    return null;
  };

  return (
    <div className="min-w-0 w-full">
      {disabled ? (
        <Input
          size="small"
          disabled
          value={Array.isArray(value) ? value.join(" - ") : String(value ?? "")}
        />
      ) : (
        <TimeSelector
          onlyTimeSelect
          className="w-full"
          defaultValue={{
            selectValue: selectValue,
            rangePickerVaule: formatRangeValue(rangeValue),
          }}
          onChange={handleChange}
        />
      )}
    </div>
  );
};

function defaultParamValue(type: string): ParamItem["value"] {
  switch (type) {
    case "conditionFilter": return { logic: "AND", items: [] };
    case "boolean": return false;
    case "number": return null;
    case "timeRange": return 10080;
    case "dateRange": return { ...DEFAULT_DATE_RANGE_VALUE };
    default: return "";
  }
}

const ParamTable = React.forwardRef<ParamTableRef, ParamTableProps>(
  ({ params, onChange, readOnly = false, sourceType, allowedTypes }, ref) => {
    const { t } = useTranslation();
    const { validation, validate, clearValidation, edit, commit, addAfter, remove } =
      useSourceRows(params, onChange, createDefaultParam, (rows) => validateParams(rows, { sourceType }));

    const paramTypeOptions = [
      { label: t("dataSource.paramTypes.string"), value: "string" },
      { label: t("dataSource.paramTypes.conditionFilter"), value: "conditionFilter" },
      { label: t("dataSource.paramTypes.number"), value: "number" },
      { label: t("dataSource.paramTypes.boolean"), value: "boolean" },
      { label: t("dataSource.paramTypes.date"), value: "date" },
      { label: t("dataSource.paramTypes.timeRange"), value: "timeRange" },
      { label: t("dataSource.paramTypes.dateRange"), value: "dateRange" },
    ].filter((option) => !allowedTypes || allowedTypes.includes(option.value));

    const filterTypeOptions: Array<{
      label: string;
      value: DataSourceParamFilterType;
    }> = [
      { label: t("dataSource.filterTypes.filter"), value: "filter" },
      { label: t("dataSource.filterTypes.fixed"), value: "fixed" },
      { label: t("dataSource.filterTypes.params"), value: "params" },
    ];

    useImperativeHandle(ref, () => ({
      validate: () => {
        const result = validate();
        if (result.missingFixedParams.length) {
          message.warning(requiredParamsMessage(result.missingFixedParams, t));
        }
        return result.isValid;
      },
      clearValidation,
    }));

    const handleDefaultChange = (val: ParamItem["value"], record: ParamItem) => {
      const value = record.type === "number" ? (val === "" ? null : Number(val)) : val;
      edit(record.id, { value });
    };

    const handleTypeChange = (type: string, id: ParamItem["id"]) => {
      onChange(params.map((item) => {
        if (item.id !== id) return item;
        const next: ParamItem = {
          ...item,
          type,
          value: defaultParamValue(type),
          filterType: item.filterType === "filter" && !isBindableDataSourceParamType(type)
            ? "params"
            : item.filterType,
        };
        if (type === "conditionFilter") {
          next.inputConfig = {
            control: "conditionFilter",
            fields: { kind: "static", items: [] },
          };
        } else if (item.inputConfig?.control === "conditionFilter") {
          delete next.inputConfig;
        }
        return next;
      }));
    };

    const columns = [
      {
        title: t("dataSource.name"),
        dataIndex: "name",
        key: "name",
        width: 120,
        render: (_: any, record: ParamItem) => (
          <Input
            size="small"
            disabled={readOnly}
            value={record.name}
            placeholder={t("dataSource.name")}
            onChange={(e) => edit(record.id, { name: e.target.value })}
            onBlur={(e) => commit(record.id, { name: e.target.value.trim() })}
            status={
              validation.duplicateNames.includes(record.name) ||
              validation.emptyNames.includes(record.id!)
                ? "error"
                : undefined
            }
          />
        ),
      },
      {
        title: t("dataSource.aliasName"),
        dataIndex: "alias_name",
        key: "alias_name",
        width: 120,
        render: (_: any, record: ParamItem) => (
          <Input
            size="small"
            disabled={readOnly}
            value={record.alias_name || ""}
            placeholder={t("dataSource.aliasName")}
            onChange={(e) => edit(record.id, { alias_name: e.target.value })}
            onBlur={(e) => commit(record.id, { alias_name: e.target.value.trim() })}
            status={validation.emptyAliases.includes(record.id!) ? "error" : undefined}
          />
        ),
      },
      {
        title: t("dataSource.paramType"),
        dataIndex: "type",
        key: "type",
        width: 110,
        render: (_: any, record: ParamItem) => (
          <Select
            size="small"
            disabled={readOnly}
            value={record.type || "string"}
            options={paramTypeOptions}
            className="w-full"
            onChange={(val) => handleTypeChange(val, record.id)}
          />
        ),
      },
      {
        title: t("dataSource.filterType"),
        dataIndex: "filterType",
        key: "filterType",
        width: 100,
        render: (_: any, record: ParamItem) => {
          const availableFilterTypeOptions = isBindableDataSourceParamType(
            record.type,
          )
            ? filterTypeOptions
            : filterTypeOptions.filter(
              (option) => option.value !== "filter",
            );
          return (
            <Select
              size="small"
              disabled={readOnly}
              value={record.filterType || "fixed"}
              options={availableFilterTypeOptions}
              status={
                validation.invalidFilterBindingIds.includes(record.id!)
                  ? "error"
                  : undefined
              }
              className="w-full"
              onChange={(val) => edit(record.id, { filterType: val })}
            />
          );
        },
      },
      {
        title: t("dataSource.required"),
        dataIndex: "required",
        key: "required",
        width: 76,
        render: (_: unknown, record: ParamItem) => (
          <Switch
            size="small"
            aria-label={`${record.alias_name || record.name} ${t("dataSource.required")}`}
            checked={record.required === true}
            disabled={readOnly || (sourceType === SOURCE_TYPE_PROMETHEUS && record.name === "query")}
            onChange={(required) => edit(record.id, { required })}
          />
        ),
      },
      {
        title: t("dataSource.defaultValue"),
        dataIndex: "value",
        key: "value",
        width: 200,
        render: (text: any, record: ParamItem) => {
          const type = record.type || "string";
          const requiredFixed = record.filterType === "fixed" && record.required === true;
          const showRequiredBorder = requiredFixed && !isValidRequiredParamValue(record, text);
          const commonProps = {
            className: "w-full",
            ...(showRequiredBorder
              ? { style: { borderColor: "var(--color-fail)" } }
              : {}),
          };

          if (type === "date") {
            return (
              <DatePicker
                size="small"
                disabled={readOnly}
                showTime
                value={text ? dayjs(text) : undefined}
                onChange={(date: Dayjs | null) =>
                  edit(record.id, { value: date ? formatOpsRequestTime(date) : "" })
                }
                className="w-full"
                format="YYYY-MM-DD HH:mm:ss"
              />
            );
          }
          if (type === "timeRange") {
            return (
              <FormTimeSelector
                disabled={readOnly}
                value={text}
                onChange={(value) => edit(record.id, { value })}
              />
            );
          }
          if (type === "dateRange") {
            return (
              <DateRangeSelector
                disabled={readOnly}
                value={text as DateRangeValue | null}
                className="w-full"
                onChange={(value) => edit(record.id, { value })}
                status={
                  validation.invalidDateRangeIds.includes(record.id!) ? "error" : undefined
                }
              />
            );
          }
          if (type === "boolean") {
            return (
              <Switch
                disabled={readOnly}
                checked={!!text}
                onChange={(value) => edit(record.id, { value })}
              />
            );
          }
          if (type === "conditionFilter") {
            return (
              <Input
                size="small"
                disabled
                value=""
                placeholder={t("dataSource.conditionFilterValue")}
              />
            );
          }
          if (type === "number") {
            return (
              <Input
                size="small"
                disabled={readOnly}
                type="number"
                value={text ?? ""}
                placeholder={
                  requiredFixed
                    ? t("dataSource.required")
                    : t("dataSource.defaultValue")
                }
                onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                  handleDefaultChange(e.target.value, record)
                }
                {...commonProps}
              />
            );
          }
          return (
            <Input
              size="small"
              disabled={readOnly}
              value={text}
              placeholder={
                requiredFixed
                  ? t("dataSource.required")
                  : t("dataSource.defaultValue")
              }
              onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                handleDefaultChange(e.target.value, record)
              }
              {...commonProps}
            />
          );
        },
      },
      ...(readOnly
        ? []
        : [
          {
            title: t("dataSource.operation"),
            key: "action",
            width: 80,
            render: (_: any, record: ParamItem, index: number) => (
                <div className="flex justify-center gap-1">
                  <Button
                    type="text"
                    size="small"
                    icon={<PlusCircleOutlined />}
                    onClick={() => addAfter(index)}
                    className="border-0 p-1"
                  />
                  <Button
                    type="text"
                    size="small"
                    icon={<MinusCircleOutlined />}
                    onClick={() => remove(record.id)}
                    className="border-0 p-1"
                  />
                </div>
            ),
          },
        ]),
    ];

    return (
      <div className="m-0">
        <CustomTable
          rowKey="id"
          size="small"
          columns={columns}
          dataSource={params}
          pagination={false}
          bordered
          locale={{
            emptyText: (
              <CompactEmptyState description={t("common.noData")} />
            ),
          }}
        />
        {validation.duplicateNames.length > 0 && (
          <div className="mt-0.5 px-2 py-0.5 text-xs text-[var(--color-fail)]">
            {t("dataSource.duplicateParamNames")}
            {validation.duplicateNames.join("、")}
          </div>
        )}
        {validation.invalidFilterBindingIds.length > 0 && (
          <div className="mt-0.5 px-2 py-0.5 text-xs text-[var(--color-fail)]">
            {t("dataSource.invalidFilterParamType")}
          </div>
        )}
        {validation.invalidNameIds.length > 0 && (
          <div className="mt-0.5 px-2 py-0.5 text-xs text-[var(--color-fail)]">
            {t("dataSource.paramNameIdentifier")}
          </div>
        )}
        {validation.hasTooManyRanges && (
          <div className="mt-0.5 px-2 py-0.5 text-xs text-[var(--color-fail)]">
            {t("dataSource.paramSingleRange")}
          </div>
        )}
        {validation.hasConditionFilter && (
          <div className="mt-0.5 px-2 py-0.5 text-xs text-[var(--color-fail)]">
            {t("dataSource.paramConditionUnsupported")}
          </div>
        )}
      </div>
    );
  },
);

ParamTable.displayName = "ParamTable";

export default ParamTable;
