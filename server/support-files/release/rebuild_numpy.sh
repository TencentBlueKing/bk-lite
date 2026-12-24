#!/bin/sh
# NumPy 2.x 官方 x86_64 wheel 基线是 X86_V2。发布镜像在 v2 构建机上安装该 wheel 后，
# 缺少 SSSE3/SSE4.2/POPCNT 的机器无法导入。保留 pip 解析到的版本，从源码重建，
# 并把 cpu-baseline 降到 none；运行时仍按 CPU 选择可用的 SIMD 路径。
set -eu

python=${PYTHON:-python3}
numpy_version=$("$python" -c 'from importlib.metadata import version; print(version("numpy"))')
apt-get update
apt-get install -y --no-install-recommends \
    build-essential pkg-config libopenblas-dev liblapack-dev
"$python" -m pip install --no-cache-dir --force-reinstall --no-deps \
    --no-binary=numpy \
    -Csetup-args=-Dcpu-baseline=none \
    "numpy==$numpy_version"
"$python" - <<'PY'
import numpy

baseline = list(numpy._core._multiarray_umath.__cpu_baseline__)
blocked = {"X86_V2", "X86_V3", "X86_V4", "SSSE3", "SSE41", "SSE42", "POPCNT"}
bad = [name for name in baseline if name in blocked]
if bad:
    raise SystemExit("NumPy baseline still requires %s: %s" % (",".join(bad), baseline))
print("numpy", numpy.__version__, "baseline", baseline)
PY
rm -rf /var/lib/apt/lists/*
