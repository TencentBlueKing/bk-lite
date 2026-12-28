import { toChartNumber } from '../chartData';
import React, { useMemo } from 'react';
import DockerDonutChart from './dockerDonutChart';
import { DOCKER_LEVEL_ORDER } from './dockerLogLevel';

const DockerSeverityDonut: React.FC<any> = (props) => {
  const normalizedRawData = useMemo(() => {
    if (!Array.isArray(props.rawData) || props.rawData.length === 0) {
      return props.rawData;
    }

    const summary = props.rawData[0] || {};
    const total = toChartNumber(summary.total_count);
    const errorCount = toChartNumber(summary.error_count);
    const warnCount = toChartNumber(summary.warn_count);
    const infoCount = toChartNumber(summary.info_count);
    const debugCount = toChartNumber(summary.debug_count);
    const unknownCount = Math.max(
      total - errorCount - warnCount - infoCount - debugCount,
      0
    );

    const counts = {
      ERROR: errorCount,
      WARN: warnCount,
      INFO: infoCount,
      DEBUG: debugCount,
      UNKNOWN: unknownCount
    };

    return DOCKER_LEVEL_ORDER.filter((level) => counts[level] > 0).map(
      (level) => ({ level, cnt: counts[level] })
    );
  }, [props.rawData]);

  const normalizedConfig = {
    ...props.config,
    displayMaps: {
      key: 'level',
      value: 'cnt'
    }
  };

  return (
    <DockerDonutChart
      {...props}
      rawData={normalizedRawData}
      config={normalizedConfig}
    />
  );
};

export default DockerSeverityDonut;
