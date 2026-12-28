"use client";

import React from "react";
import { Form, Input, InputNumber, Radio, Select } from "antd";
import { useTranslation } from "@/utils/i18n";
import type { DataConnectionItem } from "@/app/ops-analysis/types/dataConnection";
import { PASSWORD_PLACEHOLDER } from "../connectionConfig";

export interface LibraryConnectionProps {
  definitionReadOnly: boolean;
  useSharedConnection: boolean;
  connectionList: DataConnectionItem[];
  extractButton: React.ReactNode;
}

type ConnectionModeProps = Omit<LibraryConnectionProps, "extractButton"> & {
  override: "database" | "index" | "path";
  children: React.ReactNode;
};

export const ConnectionModeFields: React.FC<ConnectionModeProps> = ({
  definitionReadOnly: disabled,
  useSharedConnection,
  connectionList,
  override,
  children,
}) => {
  const { t } = useTranslation();
  const label = {
    database: t("dataConnection.overrideDatabase"),
    index: t("dataConnection.overrideIndex"),
    path: t("dataConnection.relativePath"),
  }[override];

  return (
    <>
      <Form.Item
        name="connection_mode"
        label={t("dataConnection.title")}
        className="!mb-2"
        initialValue="connection"
      >
        <Radio.Group disabled={disabled}>
          <Radio.Button value="connection">
            {t("dataConnection.useConnection")}
          </Radio.Button>
          <Radio.Button value="inline">
            {t("dataConnection.useInline")}
          </Radio.Button>
        </Radio.Group>
      </Form.Item>
      {useSharedConnection ? (
        <>
          <Form.Item
            name="connection"
            label={t("dataConnection.selectConnection")}
            className="!mb-2"
            rules={[{ required: true, message: t("common.selectMsg") }]}
          >
            <Select
              disabled={disabled}
              placeholder={t("common.selectMsg")}
              options={connectionList.map((item) => ({
                label: `${item.name}${item.endpoint_summary ? ` (${item.endpoint_summary})` : ""}`,
                value: item.id,
              }))}
              showSearch
              optionFilterProp="label"
            />
          </Form.Item>
          <Form.Item name={["connection_overrides", override]} label={label} className="!mb-2">
            <Input
              disabled={disabled}
              placeholder={override === "path" ? "/api/v1/items" : t(`dataSource.${override}`)}
            />
          </Form.Item>
        </>
      ) : children}
    </>
  );
};

export const ConnectionUrlField: React.FC<{
  placeholder: string;
  disabled: boolean;
}> = ({ placeholder, disabled }) => {
  const { t } = useTranslation();
  return (
    <Form.Item
      name={["connection_config", "url"]}
      label={t("dataSource.url")}
      className="!mb-2"
      rules={[{ required: true, message: t("common.inputMsg") }]}
    >
      <Input placeholder={placeholder} disabled={disabled} />
    </Form.Item>
  );
};

interface CredentialProps {
  disabled: boolean;
  hasSavedSource: boolean;
}

export const CredentialFields: React.FC<CredentialProps & {
  field: "password" | "api_key" | "token";
}> = ({ field, disabled, hasSavedSource }) => {
  const { t } = useTranslation();
  const form = Form.useFormInstance();
  const name = ["connection_config", field];
  const rules = [{ required: true, message: t("common.inputMsg") }];

  return (
    <>
      {field === "password" && (
        <Form.Item
          name={["connection_config", "username"]}
          label={t("dataSource.username")}
          className="!mb-2"
          rules={rules}
        >
          <Input disabled={disabled} />
        </Form.Item>
      )}
      <Form.Item
        name={name}
        label={t(field === "api_key" ? "dataSource.apiKey" : `dataSource.${field}`)}
        className="!mb-2"
        rules={rules}
      >
        <Input.Password
          autoComplete="new-password"
          disabled={disabled}
          onFocus={(event) => {
            if (hasSavedSource && event.target.value === PASSWORD_PLACEHOLDER) {
              form.setFieldValue(name, "");
            }
          }}
          onBlur={(event) => {
            if (hasSavedSource && !event.target.value?.trim()) {
              form.setFieldValue(name, PASSWORD_PLACEHOLDER);
            }
          }}
        />
      </Form.Item>
    </>
  );
};

export const ConnectionAuthFields: React.FC<CredentialProps & {
  source: "elasticsearch" | "prometheus";
  authType: string;
}> = ({ source, authType, disabled, hasSavedSource }) => {
  const { t } = useTranslation();
  const isPrometheus = source === "prometheus";
  const tokenType = isPrometheus ? "bearer" : "api_key";
  const tokenField = isPrometheus ? "token" : "api_key";
  const field = authType === "basic" ? "password" : authType === tokenType ? tokenField : null;
  const timeout = (
    <Form.Item
      name={["connection_config", "timeout_seconds"]}
      label={t("dataSource.timeout")}
      className="!mb-2"
      initialValue={30}
    >
      <InputNumber min={1} max={isPrometheus ? 120 : 60} className="w-full" disabled={disabled} />
    </Form.Item>
  );

  return (
    <>
      <Form.Item
        name={["connection_config", "auth_type"]}
        label={t("dataSource.authType")}
        className="!mb-2"
        initialValue="none"
      >
        <Select
          disabled={disabled}
          options={[
            { label: t("dataSource.authTypes.none"), value: "none" },
            { label: t("dataSource.authTypes.basic"), value: "basic" },
            {
              label: t(isPrometheus ? "dataSource.authTypes.bearer" : "dataSource.authTypes.apiKey"),
              value: tokenType,
            },
          ]}
        />
      </Form.Item>
      {!isPrometheus && timeout}
      {field && (
        <CredentialFields key={field} field={field} disabled={disabled} hasSavedSource={hasSavedSource} />
      )}
      {isPrometheus && timeout}
    </>
  );
};
