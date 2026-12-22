"""各模型的筛选规则必须保留自身字段和调用方传入的查询范围。"""

import pytest

from apps.mlops.tests.test_views_actions_param import ALGO_IDS, ALGOS, _model, _view_module


@pytest.mark.django_db
@pytest.mark.parametrize("suffix,prefix,model_module,basename", ALGOS, ids=ALGO_IDS)
def test_dataset_filter_keeps_prefiltered_scope(suffix, prefix, model_module, basename):
    dataset = _model(model_module, basename, "Dataset")
    own = dataset.objects.create(name="East-Report", team=[1], created_by="owner")
    dataset.objects.create(name="East-Other", team=[2], created_by="owner")
    irrelevant = dataset.objects.create(name="West-Other", team=[1], created_by="owner")
    allowed = dataset.objects.filter(pk__in=[own.pk, irrelevant.pk])
    view = getattr(_view_module(suffix), f"{basename}DatasetViewSet")
    filtered = view.filterset_class(data={"name": "east", "created_by": "OWN"}, queryset=allowed)
    assert filtered.is_valid()
    assert list(filtered.qs) == [own]


@pytest.mark.parametrize("suffix,prefix,model_module,basename", ALGOS, ids=ALGO_IDS)
def test_training_data_split_and_dataset_name_parameters(suffix, prefix, model_module, basename):
    view = getattr(_view_module(suffix), f"{basename}TrainDataViewSet")
    filters = view.filterset_class(data={"is_test_data": "true"})
    expected = "dataset_name" if suffix == "anomaly_detection" else "dataset__name"
    assert filters.filters[expected].field_name == "dataset__name"
    assert filters.is_valid()
    if suffix == "object_detection":
        assert "is_test_data" not in filters.form.cleaned_data
    else:
        assert filters.form.cleaned_data["is_test_data"] is True


@pytest.mark.parametrize("suffix,prefix,model_module,basename", ALGOS, ids=ALGO_IDS)
def test_serving_query_parameter_names(suffix, prefix, model_module, basename):
    view = getattr(_view_module(suffix), f"{basename}ServingViewSet")
    fields = view.filterset_class.base_filters
    image = suffix in {"image_classification", "object_detection"}
    assert ("train_job__algorithm" in fields) == image
    assert ("created_at" in fields) == image
    assert ("port" in fields) == (image or suffix == "log_clustering")
    assert ("model_version" in fields) == (suffix in {"timeseries_predict", "log_clustering"})
