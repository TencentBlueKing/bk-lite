'use client';

import { useTranslation } from '@/utils/i18n';

interface Props { mode: 'options' | 'value' | 'table'; source?: string; number?: boolean; tree?: boolean; advanced?: boolean; fill?: boolean; embedded?: boolean }
export function FieldFetchGuide({ mode, source, number, tree, advanced, fill, embedded }: Props) {
  const { t } = useTranslation();
  if (advanced) return <div className="text-sm leading-6 text-[var(--color-text-2)]">
    {!embedded && <h2 className="text-sm font-medium leading-5 text-[var(--color-text-1)]">{t('itsm.fetchGuide.advancedTitle')}</h2>}
    <dl className={embedded ? 'space-y-3' : 'mt-3 space-y-3'}>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.rowsTitle')}</dt><dd>{t('itsm.fetchGuide.rowsHelp')}</dd></div>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.parametersTitle')}</dt><dd>{t('itsm.fetchGuide.parametersHelp')}</dd><dd className="mt-1 break-all font-mono">{t('itsm.fetchGuide.pythonExample')} {'{"rows":[],"params":{"amount":100}}'}</dd></div>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.pathTitle')}</dt><dd>{t('itsm.fetchGuide.pathHelp')}</dd></div>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.columnsTitle')}</dt><dd>{t('itsm.fetchGuide.columnsHelp')} {'{"name":"title","amount":"count"}'}</dd></div>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.transformTitle')}</dt><dd>{t('itsm.fetchGuide.transformHelp')}</dd></div>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.timingTitle')}</dt><dd>{t('itsm.fetchGuide.timingHelp')}</dd></div>
      <div><dt className="font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.testValuesTitle')}</dt><dd>{t('itsm.fetchGuide.testValuesHelp')} {'{"department":"operations","amount":100}'}</dd></div>
    </dl>
  </div>;
  const example = mode === 'options'
    ? source === 'dictionary' && !tree ? '[{"value":"high","label":"High priority"}]' : tree ? '[{"value":"bj","label":"Beijing","children":[{"value":"room1","label":"Room 1"}]}]' : source === 'python' || source === 'table' ? '[{"id":"device1","name":"Database server"}]' : '{"data":{"items":[{"id":"device1","name":"Database server"}]}}'
    : mode === 'table' ? '[{"name":"Database server","amount":2}]' : source === 'python' || source === 'table' ? number ? '[{"amount":100}]' : '[{"name":"Database server"}]' : number ? '{"data":{"total":100}}' : '{"data":{"name":"Database server"}}';
  return <div className="text-sm leading-6 text-[var(--color-text-2)]">
    {!embedded && <h2 className="text-sm font-medium leading-5 text-[var(--color-text-1)]">{t('itsm.fetchGuide.title')}</h2>}
    <ol className="mt-3 list-decimal space-y-1 pl-4">
      <li>{t('itsm.fetchGuide.chooseSource')} {source === 'dictionary' ? t('itsm.fetchGuide.dictionarySource') : source === 'table' ? t('itsm.fetchGuide.tableSource') : t('itsm.fetchGuide.actionSource')}</li>
      <li>{t('itsm.fetchGuide.testFields')}</li>
      <li>{source === 'dictionary' ? t('itsm.fetchGuide.dictionaryMapping') : mode === 'options' ? t('itsm.fetchGuide.optionsMapping') : mode === 'table' ? t('itsm.fetchGuide.tableMapping') : t('itsm.fetchGuide.valueMapping', undefined, { type: number ? t('itsm.fetchGuide.number') : t('itsm.fetchGuide.text') })}{source !== 'dictionary' && source !== 'table' && mode !== 'value' && ` ${t('itsm.fetchGuide.listMapping')}`}</li>
      <li>{t('itsm.fetchGuide.verifyMapping')}</li>
    </ol>
    <p className="mt-3 font-medium text-[var(--color-text-1)]">{t('itsm.fetchGuide.exampleTitle')}</p>
    <pre className="max-h-36 overflow-auto whitespace-pre-wrap break-all rounded bg-[var(--color-fill-1)] p-2 leading-5">{example}</pre>
    <p>{source === 'dictionary' ? t('itsm.fetchGuide.dictionaryExample') : mode === 'options' ? tree ? t('itsm.fetchGuide.treeExample') : source === 'python' ? t('itsm.fetchGuide.pythonExampleMapping') : source === 'table' ? t('itsm.fetchGuide.tableExampleMapping') : t('itsm.fetchGuide.apiExampleMapping') : mode === 'table' ? t('itsm.fetchGuide.tableRowExample') : t('itsm.fetchGuide.valueExample', undefined, { path: source === 'table' ? number ? 'amount' : 'name' : source === 'python' ? number ? '0.amount' : '0.name' : number ? 'data.total' : 'data.name' })}</p>
    {mode === 'options' && fill && <p className="mt-2">{t('itsm.fetchGuide.fillOthers')}</p>}
    <details className="mt-3"><summary className="cursor-pointer text-sm font-medium leading-5 text-[var(--color-text-1)]">{t('itsm.fetchGuide.troubleshootTitle')}</summary>
      <ul className="list-disc space-y-1 pl-4">
        <li>{t('itsm.fetchGuide.missingParameter')}</li>
        <li>{t('itsm.fetchGuide.emptyList')}</li>
        <li>{t('itsm.fetchGuide.missingPath')}</li>
        <li>{t('itsm.fetchGuide.typeMismatch')}</li>
        <li>{t('itsm.fetchGuide.permissionError')}</li>
      </ul>
    </details>
  </div>;
}
