export function tableColumn<Title>(
  field: string,
  title: Title
): { title: Title; dataIndex: string; key: string };
export function tableColumn<Title, Options extends object>(
  field: string,
  title: Title,
  options: Options
): { title: Title; dataIndex: string; key: string } & Options;
export function tableColumn(field: string, title: unknown, options?: object) {
  return { title, dataIndex: field, key: field, ...options };
}
