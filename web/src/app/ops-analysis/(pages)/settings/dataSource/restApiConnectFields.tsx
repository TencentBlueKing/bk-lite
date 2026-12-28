"use client";

import React from "react";
import { Form, Input, InputNumber, Select } from "antd";
import { useTranslation } from "@/utils/i18n";
import { ConnectCard } from "./operateModalFormLayout";
import {
  ConnectionModeFields,
  ConnectionUrlField,
  type LibraryConnectionProps,
} from "./connectionFields";

export const RestApiConnectFields: React.FC<LibraryConnectionProps> = ({
  definitionReadOnly,
  useSharedConnection,
  connectionList,
  extractButton,
}) => {
  const { t } = useTranslation();

  return (
    <Form.Item>
      <ConnectCard>
        <ConnectionModeFields
          definitionReadOnly={definitionReadOnly}
          useSharedConnection={useSharedConnection}
          connectionList={connectionList}
          override="path"
        >
          <ConnectionUrlField placeholder="https://example.com/api" disabled={definitionReadOnly} />
        </ConnectionModeFields>
        <div className="grid grid-cols-2 gap-x-3">
          <Form.Item
            name={["connection_config", "method"]}
            label={t("dataSource.method")}
            className="!mb-2"
            initialValue="GET"
          >
            <Select
              disabled={definitionReadOnly}
              options={[
                { label: "GET", value: "GET" },
                { label: "POST", value: "POST" },
              ]}
            />
          </Form.Item>
          <Form.Item
            name={["connection_config", "timeout"]}
            label={t("dataSource.timeout")}
            className="!mb-2"
            initialValue={10}
          >
            <InputNumber min={1} max={30} className="w-full" disabled={definitionReadOnly} />
          </Form.Item>
          <Form.Item
            name={["query_config", "response_path"]}
            label={t("dataSource.responsePath")}
            className="!mb-2"
          >
            <Input placeholder="data.items" disabled={definitionReadOnly} />
          </Form.Item>
        </div>
        {!useSharedConnection && (
          <Form.Item
            name={["connection_config", "headersText"]}
            label={t("dataSource.headers")}
            className="!mb-2"
          >
            <Input.TextArea
              rows={3}
              placeholder='{"Authorization":"Bearer ..."}'
              disabled={definitionReadOnly}
            />
          </Form.Item>
        )}
        <Form.Item
          name={["query_config", "paramsText"]}
          label={t("dataSource.urlParams")}
          className="!mb-2"
        >
          <Input.TextArea rows={3} placeholder='{"page":1}' disabled={definitionReadOnly} />
        </Form.Item>
        <Form.Item
          name={["query_config", "bodyText"]}
          label={t("dataSource.requestBody")}
          className="!mb-2"
        >
          <Input.TextArea rows={3} placeholder='{"limit":50}' disabled={definitionReadOnly} />
        </Form.Item>
        {extractButton}
      </ConnectCard>
    </Form.Item>
  );
};
