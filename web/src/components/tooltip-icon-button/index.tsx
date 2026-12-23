import { Button, Tooltip, type ButtonProps } from 'antd';

type TooltipIconButtonProps = Omit<ButtonProps, 'aria-label' | 'type' | 'size' | 'children'> & {
  label: string;
};

export function TooltipIconButton({ label, ...button }: TooltipIconButtonProps) {
  return (
    <Tooltip title={label}>
      <Button type="text" size="small" aria-label={label} {...button} />
    </Tooltip>
  );
}
