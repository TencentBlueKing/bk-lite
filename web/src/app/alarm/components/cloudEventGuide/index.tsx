'use client';

import React from 'react';
import { Alert, Descriptions, Empty, Table } from 'antd';
import { useTranslation } from '@/utils/i18n';
import ExampleCopyBlock from '@/app/alarm/components/exampleCopyBlock';
import { withProductBrand } from '@/app/alarm/utils/productBrand';
import {
  AlertSourceIntegrationGuide,
  IntegrationGuideStepItem,
} from '@/app/alarm/types/integration';

interface CloudEventGuideProps {
  guide?: AlertSourceIntegrationGuide;
  credentialsSlot?: React.ReactNode;
  selectedTeamSecret?: string;
}

const headingClassName = 'mb-3 font-medium pl-2 border-l-2 border-[var(--color-primary)] leading-tight';
const proseClassName = 'mb-2 text-[13px] leading-6 text-[var(--color-text-1)]';

const TENCENT_CONSOLE_FIGURES = [
  { src: '/guide-assets/tencent/event-rules.png', alt: '腾讯云事件规则列表，云服务默认事件集上的消息推送规则' },
  { src: '/guide-assets/tencent/event-target.png', alt: '添加事件目标：消息推送、通用通知模板、自定义 webhook、CloudEvent 格式' },
];

const LEVEL_NAME: Record<string, string> = {
  '0': '严重',
  '1': '错误',
  '2': '警告',
  '3': '提醒',
};

export function isCloudEventGuideSource(sourceId?: string) {
  return sourceId === 'aliyun_eventbridge' || sourceId === 'tencent_eventbus';
}

const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '0.0.0.0', '::1']);

function withSelectedSecret(raw: string | undefined, secret?: string) {
  if (!raw) return '';
  if (!secret) return raw;
  return raw.split('{{TEAM_SECRET}}').join(secret);
}

function browserOrigin() {
  if (typeof window === 'undefined') return '';
  if (LOOPBACK_HOSTS.has(window.location.hostname)) return '';
  return window.location.origin.replace(/\/$/, '');
}

function presentCallbackText(raw: string | undefined, sourceId?: string) {
  const path = sourceId ? `/api/v1/alerts/api/source/${sourceId}/webhook/` : '';
  let text = raw || (path ? `{url}${path}` : '');
  text = text.replace(/https?:\/\/(127\.0\.0\.1|localhost|0\.0\.0\.0)(:\d+)?/g, '{url}');
  const origin = browserOrigin();
  if (origin) {
    text = text.split('{url}').join(origin);
  }
  return text;
}

function stepText(step: string | IntegrationGuideStepItem) {
  if (typeof step === 'string') return step;
  return step.title || step.description || step.content || '';
}

const CloudEventGuide = ({ guide, credentialsSlot, selectedTeamSecret }: CloudEventGuideProps) => {
  const { t } = useTranslation();
  const brand = (value?: string | null) => withProductBrand(value || '');
  if (!guide) {
    return <Empty />;
  }

  const ready = Boolean(selectedTeamSecret);
  const secret = ready ? selectedTeamSecret : undefined;
  const sourceId = guide.source_id;
  const isTencent = sourceId === 'tencent_eventbus';
  const showText = (raw?: string) => withSelectedSecret(presentCallbackText(raw, sourceId), secret);
  const queryUrl = showText(guide.webhook_url_with_secret);
  const callbackUrl = showText(guide.webhook_url);
  const examples = guide.example_items?.length
    ? guide.example_items
    : (guide.examples?.CURL
      ? [{ title: 'CURL', explain: guide.description || '', lands: [], curl: guide.examples.CURL }]
      : []);
  const python = showText(guide.examples?.Python);
  const base = guide.base_info;
  const mapping = guide.field_mapping || [];
  const referenceSections = (
    <>
      <section>
        <h4 className={headingClassName}>{t('integration.eventFieldsMapping')}</h4>
        {guide.field_mapping_note ? (
          <p className={proseClassName}>{brand(guide.field_mapping_note)}</p>
        ) : null}
        <Descriptions bordered size="small" column={1} styles={{ label: { width: 148 } }}>
          {mapping.map((row) => (
            <Descriptions.Item key={row.field} label={row.field}>
              {brand(row.from)}
            </Descriptions.Item>
          ))}
        </Descriptions>
      </section>
      <section>
        <h4 className={headingClassName}>{t('integration.eventFieldsDescription')}</h4>
        <Descriptions bordered size="small" column={1} styles={{ label: { width: 148 } }}>
          {mapping.map((row) => (
            <Descriptions.Item key={`${row.field}-detail`} label={row.field}>
              {brand(row.detail)}
            </Descriptions.Item>
          ))}
        </Descriptions>
      </section>
      <section>
        <h4 className={headingClassName}>{t('integration.exampleRequests')}</h4>
        {guide.description ? <p className={proseClassName}>{brand(guide.description)}</p> : null}
        {examples.map((item) => (
          <div key={item.title} className="mb-4">
            <h5 className="mb-2 text-[14px] font-medium text-[var(--color-text-1)]">{item.title}</h5>
            {item.explain ? <p className={proseClassName}>{brand(item.explain)}</p> : null}
            {item.lands?.length ? (
              <>
                <div className="mb-2 text-[13px] text-[var(--color-text-3)]">{t('integration.cloudGuideLands')}</div>
                <pre className="mb-3 whitespace-pre-wrap break-all rounded border border-[var(--color-border-1)] bg-[var(--color-bg-5)] p-3 text-[13px] leading-relaxed text-[var(--color-text-1)]">
                  {item.lands.join('\n')}
                </pre>
              </>
            ) : null}
            <ExampleCopyBlock text={showText(item.curl)} enabled={ready && Boolean(item.curl)} />
          </div>
        ))}
        {python ? (
          <div>
            <div className="mb-2 text-[13px] text-[var(--color-text-3)]">Python</div>
            <ExampleCopyBlock text={python} enabled={ready && Boolean(python)} />
          </div>
        ) : null}
      </section>
      <section>
        <h4 className={headingClassName}>{t('integration.cloudGuideCatalog')}</h4>
        {guide.catalog_text ? (
          <pre className="mb-3 whitespace-pre-wrap break-all rounded border border-[var(--color-border-1)] bg-[var(--color-bg-5)] p-3 text-[13px] leading-relaxed text-[var(--color-text-1)]">
            {guide.catalog_text}
          </pre>
        ) : null}
        <Table
          size="small"
          pagination={false}
          rowKey="event"
          dataSource={guide.report_fields || []}
          columns={[
            { title: '事件名', dataIndex: 'event' },
            { title: '中文名', dataIndex: 'title' },
            {
              title: '级别',
              dataIndex: 'level',
              render: (level: string) => `${level} ${LEVEL_NAME[level] || ''}`.trim(),
            },
            { title: '资源', dataIndex: 'resource' },
            {
              title: '告警',
              dataIndex: 'stateless',
              render: (stateless: boolean) => (stateless ? '只记事件' : '可建告警'),
            },
          ]}
        />
      </section>
    </>
  );

  return (
    <div className="guide-scroll flex max-h-[calc(100vh-330px)] flex-col gap-4 overflow-y-auto pr-10">
      {credentialsSlot}
      {ready ? null : (
        <Alert type="info" showIcon message={t('integration.cloudGuideSelectSecretHint')} />
      )}

      {isTencent ? (
        <section>
          <h4 className={headingClassName}>{t('integration.cloudGuideQueryUrl')}</h4>
          <ExampleCopyBlock text={queryUrl || callbackUrl} enabled={ready && Boolean(queryUrl || callbackUrl) && !(queryUrl || callbackUrl).includes('{url}')} />
          {guide.steps?.length ? (
            <ol className="mt-3 list-decimal space-y-2 pl-5 text-[13px] leading-6 text-[var(--color-text-1)]">
              {guide.steps.map((step, index) => (
                <li key={`${index}-${stepText(step)}`}>{brand(stepText(step))}</li>
              ))}
            </ol>
          ) : null}
        </section>
      ) : (
        <section>
          <h4 className={headingClassName}>{t('integration.baseInfo')}</h4>
          {callbackUrl.includes('{url}') ? (
            <p className={proseClassName}>{t('integration.cloudGuideUrlNote')}</p>
          ) : null}
          <Descriptions bordered size="small" column={1} styles={{ label: { width: 120 } }}>
            <Descriptions.Item label="ID">{base?.id || sourceId}</Descriptions.Item>
            <Descriptions.Item label="url">{base?.url || `/api/v1/alerts/api/source/${sourceId}/webhook/`}</Descriptions.Item>
            <Descriptions.Item label="method">{base?.method || 'POST'}</Descriptions.Item>
            <Descriptions.Item label="headers">
              {showText(JSON.stringify(base?.headers || { SECRET: '{{TEAM_SECRET}}' }))}
            </Descriptions.Item>
            <Descriptions.Item label="params">{JSON.stringify(base?.params || {})}</Descriptions.Item>
            <Descriptions.Item label="content_type">{base?.content_type || 'application/json'}</Descriptions.Item>
            <Descriptions.Item label="description">{base?.description || guide.description}</Descriptions.Item>
          </Descriptions>
          <div className="mt-3">
            <ExampleCopyBlock text={callbackUrl} enabled={Boolean(callbackUrl) && !callbackUrl.includes('{url}')} />
          </div>
          {guide.webhook_url_with_secret ? (
            <div className="mt-3">
              <p className="mb-2 text-[13px] leading-6 text-[var(--color-text-2)]">
                {t('integration.cloudGuideQueryUrl')}
              </p>
              <ExampleCopyBlock text={queryUrl} enabled={ready && Boolean(queryUrl) && !queryUrl.includes('{url}')} />
            </div>
          ) : null}
        </section>
      )}

      {(guide.sections || []).map((section) => (
        <section key={section.title}>
          <h4 className={headingClassName}>{section.title}</h4>
          {section.paragraphs.map((paragraph) => (
            <p key={paragraph} className={proseClassName}>{brand(paragraph)}</p>
          ))}
          {section.title === '腾讯云控制台怎么填' ? (
            <div className="mt-3 space-y-3">
              {TENCENT_CONSOLE_FIGURES.map((figure) => (
                <figure key={figure.src}>
                  <img
                    src={figure.src}
                    alt={figure.alt}
                    className="w-full rounded-[12px] border border-[var(--color-border-1)]"
                  />
                  <figcaption className="mt-1 text-[12px] leading-5 text-[var(--color-text-3)]">{figure.alt}</figcaption>
                </figure>
              ))}
            </div>
          ) : null}
        </section>
      ))}

      {guide.sections?.length ? null : (
        <section>
          <h4 className={headingClassName}>{t('integration.cloudGuideSteps')}</h4>
          <ol className="list-decimal space-y-2 pl-5 text-[13px] leading-6 text-[var(--color-text-1)]">
            {(guide.steps || []).map((step, index) => (
              <li key={`${index}-${stepText(step)}`}>{brand(stepText(step))}</li>
            ))}
          </ol>
        </section>
      )}

      {isTencent ? (
        <details className="rounded-[12px] border border-[var(--color-border-1)] px-4 py-3">
          <summary className="cursor-pointer text-[14px] font-medium text-[var(--color-text-1)]">{t('integration.cloudGuideTroubleshoot')}</summary>
          <div className="mt-4 flex flex-col gap-4">
            {referenceSections}
          </div>
        </details>
      ) : referenceSections}

      {guide.key_reminders?.length ? (
        <Alert
          type="warning"
          showIcon
          message={t('integration.cloudGuideReminders')}
          description={(
            <ul className="mb-0 list-disc pl-4">
              {guide.key_reminders.map((item) => (
                <li key={item}>{brand(item)}</li>
              ))}
            </ul>
          )}
        />
      ) : null}
    </div>
  );
};

export default CloudEventGuide;
