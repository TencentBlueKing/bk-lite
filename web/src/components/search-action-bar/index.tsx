import React from 'react';
import type { SearchProps } from 'antd/es/input/Search';
import KeywordSearch from '@/components/keyword-search';
import ToolbarSplitShell from '@/components/toolbar-split-shell';

export interface SearchActionBarProps {
  searchProps: SearchProps;
  scope?: React.ReactNode;
  filters?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
  searchClassName?: string;
  spacing?: 'default' | 'flush';
  /** grouped 把查询和操作靠右成组；split 为查询筛选靠左、业务操作靠右。默认 grouped。内容区没有标题、说明、Tab 时由调用方传 split。 */
  layout?: 'grouped' | 'split';
}

const SearchActionBar: React.FC<SearchActionBarProps> = ({
  searchProps,
  scope,
  filters,
  actions,
  className = '',
  searchClassName = '',
  spacing = 'default',
  layout = 'grouped',
}) => {
  const {
    className: rawSearchClassName,
    allowClear,
    enterButton: _enterButton,
    onSearch,
    ...restSearchProps
  } = searchProps;

  const search = (
    <KeywordSearch
      allowClear={allowClear ?? true}
      className={`w-60 ${rawSearchClassName || ''} ${searchClassName}`.trim()}
      onSearch={typeof onSearch === 'function'
        ? (value, source) => onSearch(value, undefined, { source: source === 'clear' ? 'clear' : 'input' })
        : undefined}
      {...restSearchProps}
    />
  );

  const query = (
    <>
      {scope}
      {search}
      {filters}
    </>
  );

  if (layout === 'split') {
    return (
      <ToolbarSplitShell
        spacing={spacing}
        className={className}
        leadingClassName="gap-2"
        leading={query}
        trailing={actions}
      />
    );
  }

  return (
    <ToolbarSplitShell
      spacing={spacing}
      className={className}
      trailingClassName="gap-x-4"
      trailing={(
        <>
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {query}
          </div>
          {actions ? (
            <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
              {actions}
            </div>
          ) : null}
        </>
      )}
    />
  );
};

export default SearchActionBar;
