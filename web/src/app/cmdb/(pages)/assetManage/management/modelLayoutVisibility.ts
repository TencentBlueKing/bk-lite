interface ModelVisibilityItem {
  is_visible: boolean;
}

interface ModelVisibilityGroup {
  classification_id: string;
  is_visible: boolean;
  models: ModelVisibilityItem[];
}

export function withAllGroupsVisible<T extends ModelVisibilityGroup>(layout: T[], visible: boolean): T[] {
  return layout.map((group) => ({ ...group, is_visible: visible }));
}

export function withGroupModelsVisible<T extends ModelVisibilityGroup>(
  layout: T[],
  classificationId: string,
  visible: boolean,
): T[] {
  return layout.map((group) =>
    group.classification_id === classificationId
      ? {
        ...group,
        models: group.models.map((model) => ({ ...model, is_visible: visible })),
      }
      : group,
  );
}

export function groupVisibilityDiffers<T extends ModelVisibilityGroup>(before: T[], after: T[]): boolean {
  return before.some((group, index) => group.is_visible !== after[index]?.is_visible);
}

export function modelVisibilityDiffers<T extends ModelVisibilityGroup>(before: T[], after: T[]): boolean {
  return before.some((group, groupIndex) =>
    group.models.some(
      (model, modelIndex) => model.is_visible !== after[groupIndex]?.models[modelIndex]?.is_visible,
    ),
  );
}
