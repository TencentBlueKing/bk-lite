'use client';

import React, { useContext, useMemo } from 'react';
import { usePathname } from 'next/navigation';
import { Tooltip } from 'antd';
import { UserInfoContext } from '@/context/userInfo';
import { resolveOperableGroupTree } from '@/app/system-manager/utils/moduleRoles';
import {
  buildOrganizationPathMap,
  formatAlertOrganizationPath,
} from '@/app/alarm/utils/organizationPath';

interface OperatorWithOrgCellProps {
  team?: Array<string | number> | null;
  operatorUser?: string;
}

const OperatorWithOrgCell: React.FC<OperatorWithOrgCellProps> = ({
  team,
  operatorUser,
}) => {
  const userInfo = useContext(UserInfoContext);
  const pathname = usePathname();
  const organizationPath = useMemo(() => {
    const pathById = buildOrganizationPathMap(
      resolveOperableGroupTree(userInfo?.groupTree, userInfo?.moduleGroupTree, userInfo?.roles, pathname),
    );
    const nameById = new Map(
      (userInfo?.flatGroups || []).map(
        (group) => [String(group.id), group.name] as const
      )
    );
    return formatAlertOrganizationPath(team, pathById, nameById);
  }, [team, userInfo?.flatGroups, userInfo?.groupTree, userInfo?.moduleGroupTree, userInfo?.roles, pathname]);

  const name = operatorUser || '--';
  const tooltip = (
    <div className="max-w-[320px] whitespace-normal break-words">
      {organizationPath ? <div>{organizationPath}</div> : null}
      <div>{name}</div>
    </div>
  );

  return (
    <Tooltip title={organizationPath || operatorUser ? tooltip : undefined}>
      <div className="block w-full truncate whitespace-nowrap">{name}</div>
    </Tooltip>
  );
};

export default OperatorWithOrgCell;
