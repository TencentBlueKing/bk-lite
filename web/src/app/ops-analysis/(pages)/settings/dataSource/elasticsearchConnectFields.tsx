"use client";

import React from "react";
import { Form, Input } from "antd";
import { useTranslation } from "@/utils/i18n";
import { ELASTICSEARCH_DEFAULT_QUERY_BODY } from "./operateModalUtils";
import { ConnectCard } from "./operateModalFormLayout";
import {
  ConnectionModeFields,
  ConnectionAuthFields,
  ConnectionUrlField,
  type LibraryConnectionProps,
} from "./connectionFields";

export const ElasticsearchConnectFields: React.FC<LibraryConnectionProps & { authType: string; hasSavedSource: boolean }> = ({
  definitionReadOnly,
  useSharedConnection,
  connectionList,
  extractButton,
  authType,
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
          override="index"
        >
          <div className="grid grid-cols-2 gap-x-3">
            <ConnectionUrlField placeholder="https://es.example.com:9200" disabled={definitionReadOnly} />
            <Form.Item
              name={["connection_config", "index"]}
              label={t("dataSource.index")}
              className="!mb-2"
              rules={[{ required: true, message: t("common.inputMsg") }]}
            >
              <Input placeholder="logs-*" disabled={definitionReadOnly} />
            </Form.Item>
            <ConnectionAuthFields
              source="elasticsearch"
              authType={authType}
              disabled={definitionReadOnly}
              hasSavedSource={hasSavedSource}
            />
            <Form.Item
              name={["connection_config", "ca_cert"]}
              label={t("dataSource.caCert")}
              className="!mb-2 col-span-2"
            >
              <Input.TextArea
                rows={3}
                placeholder={"-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----"}
                disabled={definitionReadOnly}
              />
            </Form.Item>
          </div>
        </ConnectionModeFields>
        <Form.Item
          name={["query_config", "body"]}
          label={t("dataSource.queryDsl")}
          className="!mb-2"
          initialValue={ELASTICSEARCH_DEFAULT_QUERY_BODY}
          rules={[{ required: true, message: t("common.inputMsg") }]}
        >
          <Input.TextArea
            rows={6}
            disabled={definitionReadOnly}
          />
        </Form.Item>
        {extractButton}
      </ConnectCard>
    </Form.Item>
  );
};
