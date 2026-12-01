"use client";

import React from "react";
import { Form, Switch, Tooltip } from "antd";
import { QuestionCircleOutlined } from "@ant-design/icons";
import CodeEditor from "@/components/code-editor";
import { useTranslation } from "@/utils/i18n";
import ConfigBlock from "@/app/ops-analysis/components/ops-analysis-config-block";
import { transformQueryValidationMessageKey } from "@/app/ops-analysis/(pages)/settings/dataSource/operateModalUtils";

interface TransformQueryPanelProps {
  enabled: boolean;
  readOnly?: boolean;
  onEnabledChange?: (enabled: boolean) => void;
  onQueryChange?: () => void;
}

const TransformQueryPanel: React.FC<TransformQueryPanelProps> = ({
  enabled,
  readOnly = false,
  onEnabledChange,
  onQueryChange,
}) => {
  const { t } = useTranslation();
  const form = Form.useFormInstance();

  return (
    <ConfigBlock
      className="mb-3"
      title={
        <>
          <span>{t("dataSource.transform.title")}</span>
          <Tooltip
            placement="top"
            overlayStyle={{ maxWidth: 420 }}
            overlayInnerStyle={{ maxWidth: 420 }}
            title={
              <ul className="mb-0 list-disc pl-4 text-[12px] leading-5">
                <li>{t("dataSource.transform.helpBatch")}</li>
                <li>{t("dataSource.transform.helpStatement")}</li>
                <li>{t("dataSource.transform.helpQuote")}</li>
              </ul>
            }
          >
            <QuestionCircleOutlined
              aria-label={t("dataSource.transform.title")}
              className="cursor-help text-[14px] text-[var(--color-text-3)]"
            />
          </Tooltip>
          <Form.Item
            name={["transform_config", "enabled"]}
            valuePropName="checked"
            getValueFromEvent={(checked: boolean) => {
              onEnabledChange?.(checked);
              return checked;
            }}
            style={{ marginBottom: 0, marginLeft: 6 }}
          >
            <Switch
              disabled={readOnly}
              checkedChildren={t("dataSource.transform.enabled")}
              unCheckedChildren={t("dataSource.transform.disabled")}
            />
          </Form.Item>
        </>
      }
    >
      <style>{`
        .ops-transform-query-editor .ace_placeholder.ace_comment {
          color: #c6c6b0;
          opacity: 1;
          white-space: pre;
          pointer-events: none;
        }
      `}</style>
      {enabled ? (
        <Form.Item
          name={["transform_config", "query"]}
          preserve
          getValueFromEvent={(value: string) => {
            onQueryChange?.();
            return value;
          }}
          rules={[
            {
              validator: async (_, value) => {
                const messageKey = transformQueryValidationMessageKey({
                  enabled,
                  query: value,
                  script: form.getFieldValue(["transform_config", "script"]),
                });
                if (!messageKey) return;
                throw new Error(t(messageKey));
              },
            },
          ]}
          style={{ marginBottom: 0 }}
        >
          <CodeEditor
            mode="sql"
            theme="monokai"
            width="100%"
            height="220px"
            readOnly={readOnly}
            placeholder={t("dataSource.transform.placeholder")}
            className="ops-transform-query-editor"
            headerOptions={{ copy: true, fullscreen: true }}
            setOptions={{ showPrintMargin: false, useWorker: false }}
          />
        </Form.Item>
      ) : null}
    </ConfigBlock>
  );
};

export default TransformQueryPanel;
