import React from 'react';

export interface ToolbarSplitShellProps {
  leading?: React.ReactNode;
  trailing?: React.ReactNode;
  className?: string;
  leadingClassName?: string;
  trailingClassName?: string;
  spacing?: 'default' | 'flush';
}

const joinClassNames = (...values: Array<string | undefined>) =>
  values.filter(Boolean).join(' ');

const hasGapClass = (value?: string) => Boolean(value && /(?:^|\s)gap(?:-[xy])?-/.test(value));

const ToolbarSplitShell: React.FC<ToolbarSplitShellProps> = ({
  leading,
  trailing,
  className,
  leadingClassName,
  trailingClassName,
  spacing = 'default',
}) => {
  const justifyClassName = leading && trailing
    ? 'justify-between'
    : trailing
      ? 'justify-end'
      : 'justify-start';
  const spacingClassName = spacing === 'flush' ? undefined : 'mb-4';

  return (
    <div
      className={joinClassNames(
        spacingClassName,
        'flex flex-wrap items-center gap-x-4 gap-y-3',
        justifyClassName,
        className,
      )}
    >
      {leading ? (
        <div
          className={joinClassNames(
            'flex min-w-0 flex-wrap items-center',
            hasGapClass(leadingClassName) ? undefined : 'gap-2',
            leadingClassName,
          )}
        >
          {leading}
        </div>
      ) : null}
      {trailing ? (
        <div
          className={joinClassNames(
            'flex flex-wrap items-center justify-end',
            hasGapClass(trailingClassName) ? undefined : 'gap-2',
            trailingClassName,
          )}
        >
          {trailing}
        </div>
      ) : null}
    </div>
  );
};

export default ToolbarSplitShell;
