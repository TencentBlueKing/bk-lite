import { Button, type ButtonProps } from 'antd';
import PermissionWrapper from './index';

type PermissionButtonProps = ButtonProps & {
  permission: string;
};

export default function PermissionButton({ permission, ...buttonProps }: PermissionButtonProps) {
  return (
    <PermissionWrapper requiredPermissions={[permission]}>
      <Button {...buttonProps} />
    </PermissionWrapper>
  );
}
