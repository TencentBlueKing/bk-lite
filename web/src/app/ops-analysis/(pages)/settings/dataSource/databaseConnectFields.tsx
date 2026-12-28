"use client";

import React from "react";
import { Form, Input, InputNumber } from "antd";
import { useTranslation } from "@/utils/i18n";
import { ConnectCard } from "./operateModalFormLayout";
import {
  ConnectionModeFields,
  CredentialFields,
  type LibraryConnectionProps,
} from "./connectionFields";

export const DatabaseConnectFields: React.FC<LibraryConnectionProps & { hasSavedSource: boolean }> = ({
  definitionReadOnly,
  useSharedConnection,
  connectionList,
  extractButton,
  hasSavedSource,
}) => {
  const { t } = useTranslation();

  return (
    <Form.Item>
      <ConnectCard>
        <ConnectionModeFields
          definitionReadOnly={definitionReadOnly}
          useSharedConnection={useSharedConnection}
          connectionList={connectionList}
          override="database"
        >
          <div className="grid grid-cols-2 gap-x-3">
            <Form.Item
              name={["connection_config", "host"]}
              label={t("dataSource.host")}
              className="!mb-2"
              rules={[{ required: true, message: t("common.inputMsg") }]}
            >
              <Input placeholder="127.0.0.1" disabled={definitionReadOnly} />
            </Form.Item>
            <Form.Item
              name={["connection_config", "port"]}
              label={t("dataSource.port")}
              className="!mb-2"
              rules={[{ required: true, message: t("common.inputMsg") }]}
            >
              <InputNumber min={1} max={65535} className="w-full" disabled={definitionReadOnly} />
            </Form.Item>
            <Form.Item
              name={["connection_config", "database"]}
              label={t("dataSource.database")}
              className="!mb-2"
              rules={[{ required: true, message: t("common.inputMsg") }]}
            >
              <Input disabled={definitionReadOnly} />
            </Form.Item>
            <CredentialFields
              field="password"
              disabled={definitionReadOnly}
              hasSavedSource={hasSavedSource}
            />
          </div>
        </ConnectionModeFields>
        <div className="grid grid-cols-2 gap-x-3">
          <Form.Item
            name={["query_config", "table"]}
            label={t("dataSource.tableName")}
            className="!mb-2"
          >
            <Input disabled={definitionReadOnly} />
          </Form.Item>
        </div>
        <Form.Item
          name={["query_config", "sql"]}
          label={t("dataSource.sql")}
          className="!mb-2"
        >
          <Input.TextArea
            rows={3}
            placeholder="SELECT * FROM table_name"
            disabled={definitionReadOnly}
          />
        </Form.Item>
        {extractButton}
      </ConnectCard>
    </Form.Item>
  );
};
