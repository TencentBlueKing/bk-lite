interface DashboardFilters {
  instanceIds?: Array<string | number>;
  containerNames?: Array<string | number>;
}

function applyFilter(query: string, field: 'instance_id' | 'container_name', values?: Array<string | number>) {
  if (!values?.length) return query;

  const match = (value: string | number) => `${field}:"${String(value)}"`;
  const filter = values.length === 1 ? match(values[0]) : `(${values.map(match).join(' OR ')})`;
  const separator = query.indexOf('|');
  const base = (separator < 0 ? query : query.slice(0, separator)).trim();
  const merged = !base || base === '*' ? filter : `(${base}) AND ${filter}`;

  return separator < 0 ? merged : `${merged} ${query.slice(separator)}`;
}

export function applyDashboardFilters(query: string, filters: DashboardFilters) {
  const byInstance = applyFilter(query, 'instance_id', filters.instanceIds);
  return applyFilter(byInstance, 'container_name', filters.containerNames);
}
