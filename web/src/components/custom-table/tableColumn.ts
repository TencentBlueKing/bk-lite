type Column<Title, Field extends string = string, Options = unknown> = {
  title: Title;
  dataIndex: Field;
  key: string;
} & Options;

export function tableColumn<Title>(field: string, title: Title): Column<Title>;
export function tableColumn<Title, Options extends object>(
  field: string,
  title: Title,
  options: Options
): Column<Title, string, Options>;
export function tableColumn(field: string, title: unknown, options?: object) {
  return { title, dataIndex: field, key: field, ...options };
}

// Ant Design 的类型化列需要保留 dataIndex 字面量，key 仍是普通字符串。
export const recordColumn: {
  <Field extends string, Title>(field: Field, title: Title): Column<Title, Field>;
  <Field extends string, Title, Options extends object>(
    field: Field,
    title: Title,
    options: Options
  ): Column<Title, Field, Options>;
} = tableColumn;
