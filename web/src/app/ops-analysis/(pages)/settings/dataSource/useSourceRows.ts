import { useState } from "react";

export function useSourceRows<Row extends { id?: string }, Check extends { isValid: boolean }>(
  rows: Row[],
  onChange: (next: Row[]) => void,
  createRow: () => Row,
  check: (next: Row[]) => Check,
) {
  const [validation, setValidation] = useState(() => check([]));

  const validate = (next = rows) => {
    const result = check(next);
    setValidation(result);
    return result;
  };

  const replaceAndValidate = (next: Row[]) => {
    onChange(next);
    validate(next);
  };

  const patch = (id: Row["id"], changes: Partial<Row>) =>
    rows.map((row) => row.id === id ? { ...row, ...changes } : row);

  const addAfter = (index: number) => {
    const next = [...rows];
    next.splice(index + 1, 0, createRow());
    onChange(next);
  };

  return {
    validation,
    validate: () => validate(),
    clearValidation: () => setValidation(check([])),
    edit: (id: Row["id"], changes: Partial<Row>) => onChange(patch(id, changes)),
    commit: (id: Row["id"], changes: Partial<Row>) => replaceAndValidate(patch(id, changes)),
    addAfter,
    remove: (id: Row["id"]) => replaceAndValidate(rows.filter((row) => row.id !== id)),
    replaceAndValidate,
  };
}
