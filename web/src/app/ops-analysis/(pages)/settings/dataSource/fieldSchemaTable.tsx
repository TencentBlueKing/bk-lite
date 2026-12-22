"use client";

import React, { useImperativeHandle } from "react";
import { useSourceRows } from "./useSourceRows";
import { Button, Input, Select } from "antd";
import {
  MinusCircleOutlined,
  PlusCircleOutlined,
} from "@ant-design/icons";
import CustomTable from "@/components/custom-table";
import CompactEmptyState from "@/components/compact-empty-state";
import { useTranslation } from "@/utils/i18n";
import { ResponseFieldDefinition } from "@/app/ops-analysis/types/dataSource";
import {
  createDefaultSchemaField,
  SchemaField,
  validateSchemaFields,
} from "./operateModalUtils";

export interface FieldSchemaTableRef {
  validate: () => boolean;
  clearValidation: () => void;
}

interface FieldSchemaTableProps {
  schemaFields: SchemaField[];
  onChange: (schemaFields: SchemaField[]) => void;
  readOnly?: boolean;
}

const FieldSchemaTable = React.forwardRef<
  FieldSchemaTableRef,
  FieldSchemaTableProps
>(({ schemaFields, onChange, readOnly = false }, ref) => {
  const { t } = useTranslation();
  const { validation, validate, clearValidation, edit, commit, addAfter, remove, replaceAndValidate } =
    useSourceRows(schemaFields, onChange, createDefaultSchemaField, validateSchemaFields);

  const valueTypeOptions = [
    { label: t("dataSource.valueTypes.string"), value: "string" },
    { label: t("dataSource.valueTypes.number"), value: "number" },
    { label: t("dataSource.valueTypes.boolean"), value: "boolean" },
    { label: t("dataSource.valueTypes.datetime"), value: "datetime" },
  ];

  useImperativeHandle(ref, () => ({
    validate: () => validate().isValid,
    clearValidation,
  }));

  const schemaFieldColumns = [
    {
      title: t("dataSource.fieldKey"),
      dataIndex: "key",
      key: "key",
      width: 140,
      render: (_: unknown, record: SchemaField) => (
        <Input
          size="small"
          disabled={readOnly}
          value={record.key}
          placeholder={t("dataSource.fieldKey")}
          onChange={(e) => commit(record.id, { key: e.target.value })}
          status={
            validation.duplicateFieldKeys.includes(record.key) ||
            validation.emptyFieldKeys.includes(record.id)
              ? "error"
              : undefined
          }
        />
      ),
    },
    {
      title: t("dataSource.fieldTitle"),
      dataIndex: "title",
      key: "title",
      width: 140,
      render: (_: unknown, record: SchemaField) => (
        <Input
          size="small"
          disabled={readOnly}
          value={record.title}
          placeholder={t("dataSource.fieldTitle")}
          onChange={(e) => edit(record.id, { title: e.target.value })}
        />
      ),
    },
    {
      title: t("dataSource.fieldValueType"),
      dataIndex: "value_type",
      key: "value_type",
      width: 120,
      render: (_: unknown, record: SchemaField) => (
        <Select
          size="small"
          disabled={readOnly}
          value={record.value_type}
          options={valueTypeOptions}
          style={{ width: "100%" }}
          onChange={(value_type: ResponseFieldDefinition["value_type"]) => edit(record.id, { value_type })}
        />
      ),
    },
    {
      title: t("dataSource.fieldDescription"),
      dataIndex: "description",
      key: "description",
      width: 160,
      render: (_: unknown, record: SchemaField) => (
        <Input
          size="small"
          disabled={readOnly}
          value={record.description || ""}
          placeholder={t("dataSource.fieldDescription")}
          onChange={(e) => edit(record.id, { description: e.target.value })}
        />
      ),
    },
    ...(readOnly
      ? []
      : [
        {
          title: t("dataSource.operation"),
          key: "action",
          width: 80,
          render: (_: unknown, record: SchemaField, index: number) => (
              <div
                style={{
                  display: "flex",
                  gap: "4px",
                  justifyContent: "center",
                }}
              >
                <Button
                  type="text"
                  size="small"
                  icon={<PlusCircleOutlined />}
                  onClick={() => addAfter(index)}
                  style={{ border: "none", padding: "4px" }}
                />
                <Button
                  type="text"
                  size="small"
                  icon={<MinusCircleOutlined />}
                  onClick={() => remove(record.id)}
                  style={{ border: "none", padding: "4px" }}
                />
              </div>
          ),
        },
      ]),
  ];

  return (
    <div>
      <CustomTable
        rowKey="id"
        size="small"
        columns={schemaFieldColumns}
        dataSource={schemaFields}
        pagination={false}
        bordered
        locale={{
          emptyText: (
            <CompactEmptyState description={t("common.noData")} />
          ),
        }}
        rowDraggable={!readOnly && schemaFields.length > 0}
        onRowDragEnd={(targetTableData) =>
          replaceAndValidate((targetTableData || []).map((field) => ({ ...field })))
        }
      />
      {validation.duplicateFieldKeys.length > 0 && (
        <div
          style={{
            color: "var(--color-fail)",
            fontSize: "12px",
            marginTop: "2px",
            padding: "2px 8px",
          }}
        >
          {t("dataSource.duplicateFieldKeys")}
          {validation.duplicateFieldKeys.join("、")}
        </div>
      )}
    </div>
  );
});

FieldSchemaTable.displayName = "FieldSchemaTable";

export default FieldSchemaTable;
