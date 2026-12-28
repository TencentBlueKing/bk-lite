"use client";

import React from "react";
import { Form, Input, InputNumber, Select, Button, Collapse } from "antd";
import { useTranslation } from "@/utils/i18n";
import { ConnectCard } from "./operateModalFormLayout";
import { ConnectionAuthFields, ConnectionUrlField } from "./connectionFields";

interface PrometheusConnectFieldsProps {
  definitionReadOnly: boolean;
  authType: string;
  prometheusQueryType: string;
  testConnectionLoading: boolean;
  onTestConnection: () => void;
  hasSavedSource: boolean;
}

export const PrometheusConnectFields: React.FC<PrometheusConnectFieldsProps> = ({
  definitionReadOnly,
  authType,
  prometheusQueryType,
  testConnectionLoading,
  onTestConnection,
  hasSavedSource,
}) => {
  const { t } = useTranslation();

  return (
    <Form.Item>
      <ConnectCard>
        <div className="grid grid-cols-2 gap-x-3">
          <ConnectionUrlField placeholder="https://prometheus.example.com" disabled={definitionReadOnly} />
          <ConnectionAuthFields
            source="prometheus"
            authType={authType}
            disabled={definitionReadOnly}
            hasSavedSource={hasSavedSource}
          />
        </div>
        {definitionReadOnly ? null : (
          <div className="mb-3 text-right">
            <Button
              size="small"
              loading={testConnectionLoading}
              onClick={onTestConnection}
            >
              {t("dataSource.testConnection")}
            </Button>
          </div>
        )}
        <Collapse
          ghost
          items={[
            {
              key: "prometheus-preview-query",
              label: t("dataSource.prometheusPreviewQuery"),
              children: (
                <div className="grid grid-cols-2 gap-x-3">
                  <Form.Item
                    name={["query_config", "query"]}
                    label={t("dataSource.promql")}
                    className="!mb-2 col-span-2"
                    rules={[{ required: true, message: t("common.inputMsg") }]}
                  >
                    <Input.TextArea
                      rows={2}
                      placeholder="up"
                      disabled={definitionReadOnly}
                    />
                  </Form.Item>
                  <Form.Item
                    name={["query_config", "query_type"]}
                    label={t("dataSource.queryType")}
                    className="!mb-2"
                    initialValue="range"
                  >
                    <Select
                      disabled={definitionReadOnly}
                      options={[
                        { label: "range", value: "range" },
                        { label: "instant", value: "instant" },
                      ]}
                    />
                  </Form.Item>
                  {prometheusQueryType === "range" && (
                    <>
                      <Form.Item
                        name={["query_config", "time_range"]}
                        label={t("dataSource.paramTypes.timeRange")}
                        className="!mb-2"
                        initialValue={60}
                        rules={[{ required: true, message: t("common.inputMsg") }]}
                      >
                        <InputNumber
                          min={1}
                          max={44640}
                          className="w-full"
                          disabled={definitionReadOnly}
                        />
                      </Form.Item>
                      <Form.Item
                        name={["query_config", "step"]}
                        label={t("dataSource.step")}
                        className="!mb-2"
                        initialValue="1m"
                      >
                        <Input placeholder="1m" disabled={definitionReadOnly} />
                      </Form.Item>
                    </>
                  )}
                  <Form.Item
                    name={["query_config", "max_series"]}
                    label={t("dataSource.maxSeries")}
                    className="!mb-2"
                    initialValue={20}
                  >
                    <InputNumber
                      min={1}
                      max={500}
                      className="w-full"
                      disabled={definitionReadOnly}
                    />
                  </Form.Item>
                </div>
              ),
            },
          ]}
        />
      </ConnectCard>
    </Form.Item>
  );
};
