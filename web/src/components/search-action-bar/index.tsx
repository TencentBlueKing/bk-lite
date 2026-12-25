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
  /** grouped 保持搜索与操作成组；split 为查询筛选靠左、业务操作靠右。默认 grouped，因为组件看不到当前行左侧有没有标题。无左侧上下文时由调用方传 split。 */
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

  if (layout === 'split') {
    return (
      <ToolbarSplitShell
        spacing={spacing}
        className={className}
        leadingClassName="gap-2"
        leading={(
          <>
            {scope}
            {search}
            {filters}
          </>
        )}
        trailing={actions}
      />
    );
  }

  return (
    <ToolbarSplitShell
      spacing={spacing}
      className={className}
      trailing={(
        <>
          {scope}
          {search}
          {filters}
          {actions}
        </>
      )}
    />
  );
};

export default SearchActionBar;
