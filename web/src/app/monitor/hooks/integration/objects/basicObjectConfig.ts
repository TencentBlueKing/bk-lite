export function basicObjectConfig<T extends Record<string, string>>(
  instance_type: string,
  collectTypes: T
) {
  return () => ({
    instance_type,
    dashboardDisplay: [],
    groupIds: {},
    collectTypes: { ...collectTypes }
  });
}
