from pathlib import Path

import pytest


ALGORITHMS_DIR = Path(__file__).resolve().parents[1]
SERVICES = (
    "classify_anomaly_server",
    "classify_image_classification_server",
    "classify_log_server",
    "classify_object_detection_server",
    "classify_text_classification_server",
    "classify_timeseries_server",
)
REQUIRED_IGNORES = {
    ".git",
    ".env",
    ".env.*",
    ".venv/",
    "__pycache__/",
    "tests/",
    "support-files/scripts/data/",
}
SERVICE_IGNORES = {
    "classify_image_classification_server": {".yolo_runs/", "yolo_models/"},
    "classify_log_server": {"mlruns/"},
    "classify_object_detection_server": {
        ".vscode/",
        ".yolo_runs/",
        "mlruns/",
        "test_dataset/",
        "yolo_models/",
    },
    "classify_text_classification_server": {"mlruns/"},
    "classify_timeseries_server": {"mlruns/"},
}
YOLO_SERVICES = (
    "classify_image_classification_server",
    "classify_object_detection_server",
)


@pytest.mark.parametrize("service", SERVICES)
def test_docker_context_excludes_sensitive_and_development_files(service: str) -> None:
    ignore_file = ALGORITHMS_DIR / service / ".dockerignore"

    patterns = {
        line.strip()
        for line in ignore_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    expected_patterns = REQUIRED_IGNORES | SERVICE_IGNORES.get(service, set())

    assert expected_patterns <= patterns


@pytest.mark.parametrize("service", SERVICES)
def test_dockerfile_copies_local_context_without_add_side_effects(service: str) -> None:
    dockerfile = ALGORITHMS_DIR / service / "support-files/release/Dockerfile"
    instructions = dockerfile.read_text(encoding="utf-8").splitlines()

    assert instructions.count("COPY . .") == 1
    assert "ADD . ." not in instructions


@pytest.mark.parametrize("service", YOLO_SERVICES)
def test_yolo_model_guidance_matches_ignored_build_context(service: str) -> None:
    model_file = (
        ALGORITHMS_DIR
        / service
        / service
        / "training/models/yolo_model.py"
    )
    source = model_file.read_text(encoding="utf-8")

    assert "构建 Docker 镜像前将模型文件放入 yolo_models/" not in source
    assert "自定义权重请在运行时通过绝对路径提供" in source


@pytest.mark.parametrize("service", SERVICES)
def test_training_runtime_is_available_in_checkout_and_release(service: str) -> None:
    root = ALGORITHMS_DIR / service
    scripts = root / "support-files/scripts"
    shared = ALGORITHMS_DIR / "training_runtime"
    assert (scripts / "download_dataset.py").samefile(shared / "download_dataset.py")
    assert "--build-context training_runtime=../training_runtime" in (root / "Makefile").read_text()
    dockerfile = (root / "support-files/release/Dockerfile").read_text()
    assert "COPY --from=training_runtime /train.sh /download_dataset.py /training_runtime/" in dockerfile
