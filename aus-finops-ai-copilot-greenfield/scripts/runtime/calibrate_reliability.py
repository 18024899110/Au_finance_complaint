"""Create a reproducible reliability calibration schedule and report.

The report intentionally distinguishes real measurements from unavailable measurements. It never
selects or activates a configuration; that requires the registered experiment evidence and an
explicit human approval.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from itertools import combinations, product
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from apps.api.app.schemas.runtime_configuration import RuntimeReliabilityConfig

PAIRWISE_SEED = 20260729
MEASUREMENT_NAMES = (
    "dispatch_throughput_events_per_second",
    "duplicate_absorption",
    "heartbeat_write_overhead_microseconds",
    "crash_detection_recovery_milliseconds",
    "sse_reconnect_correctness",
    "idle_database_poll_microseconds",
    "message_validation_microseconds",
)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("artifacts/evaluation_reports/runtime-reliability")
    )
    return parser.parse_args()


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[int, dict[str, tuple[int, ...]]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_candidate_space(path: Path) -> tuple[int, dict[str, tuple[int, ...]]]:
    source = json.loads(path.read_text(encoding="utf-8"))
    if source.get("schema_version") != "1" or source.get("seed") != PAIRWISE_SEED:
        raise ValueError("candidate file must use the registered schema version and pairwise seed")
    unresolved = source.get("unresolved_parameters", {})
    if unresolved:
        if not isinstance(unresolved, dict) or not all(
            isinstance(key, str) and isinstance(reason, str) for key, reason in unresolved.items()
        ):
            raise ValueError("unresolved_parameters must map parameter names to reasons")
        names = ", ".join(sorted(unresolved))
        raise ValueError(f"candidate values require approval before calibration: {names}")
    raw_space = source.get("candidate_space")
    if not isinstance(raw_space, dict):
        raise ValueError("candidate_space must be an object")
    expected = set(RuntimeReliabilityConfig.model_fields)
    if set(raw_space) != expected:
        raise ValueError("candidate_space must define every and only runtime reliability field")
    space: dict[str, tuple[int, ...]] = {}
    for key, values in raw_space.items():
        if not isinstance(key, str) or not isinstance(values, list) or not values:
            raise ValueError("each candidate parameter requires a non-empty value list")
        if any(not isinstance(value, int) for value in values):
            raise ValueError("candidate values must be integers")
        space[key] = tuple(values)
    return PAIRWISE_SEED, space


# 1. 输入：调用方传入的 candidate。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _is_valid(candidate: Mapping[str, int]) -> bool:
    try:
        RuntimeReliabilityConfig.model_validate(candidate)
    except ValueError:
        return False
    return True


# 1. 输入：调用方传入的 candidate、keys。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[tuple[str, int, str, int]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _pairs(candidate: Mapping[str, int], keys: tuple[str, ...]) -> frozenset[tuple[str, int, str, int]]:
    return frozenset(
        (left, candidate[left], right, candidate[right]) for left, right in combinations(keys, 2)
    )


# 1. 输入：调用方传入的 space。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[dict[str, int]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _boundary_cases(space: Mapping[str, tuple[int, ...]]) -> list[dict[str, int]]:
    baseline = {key: values[len(values) // 2] for key, values in space.items()}
    boundaries: list[dict[str, int]] = []
    for key, values in space.items():
        for value in (values[0], values[-1]):
            candidate = baseline | {key: value}
            if _is_valid(candidate):
                boundaries.append(candidate)
    return boundaries


# 1. 输入：调用方传入的 space、seed。
# 2. 逻辑：组装评测、数据集或命令结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[dict[str, int]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def build_schedule(space: Mapping[str, tuple[int, ...]], *, seed: int) -> list[dict[str, int]]:
    keys = tuple(space)
    candidates = [
        dict(zip(keys, values, strict=True))
        for values in product(*(space[key] for key in keys))
        if _is_valid(dict(zip(keys, values, strict=True)))
    ]
    if not candidates:
        raise ValueError("candidate space contains no valid configuration")
    random.Random(seed).shuffle(candidates)
    candidate_pairs = [_pairs(candidate, keys) for candidate in candidates]
    uncovered = set().union(*candidate_pairs)
    schedule: list[dict[str, int]] = []
    while uncovered:
        best_index = max(
            range(len(candidates)), key=lambda index: len(candidate_pairs[index] & uncovered)
        )
        covered = candidate_pairs[best_index] & uncovered
        if not covered:
            raise RuntimeError("pairwise schedule cannot cover its remaining pairs")
        schedule.append(candidates[best_index])
        uncovered.difference_update(covered)
    for candidate in _boundary_cases(space):
        if candidate not in schedule:
            schedule.append(candidate)
    return schedule


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _median(values: Iterable[int]) -> int:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


# 1. 输入：调用方传入的 candidate、repetitions。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def measure_message_validation(candidate: Mapping[str, int], *, repetitions: int = 100) -> int:
    samples: list[int] = []
    for _ in range(repetitions):
        started = perf_counter_ns()
        RuntimeReliabilityConfig.model_validate(candidate)
        samples.append((perf_counter_ns() - started) // 1000)
    return _median(samples)


# 1. 输入：调用方传入的 candidate。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def evaluate_candidate(candidate: Mapping[str, int]) -> dict[str, object]:
    """Record only measurements that this runner can genuinely make today."""
    measurements: dict[str, object] = {
        name: {"status": "not_measured", "reason": "fault-injection harness not installed"}
        for name in MEASUREMENT_NAMES
    }
    measurements["message_validation_microseconds"] = {
        "status": "measured",
        "median": measure_message_validation(candidate),
        "repetitions": 100,
        "scope": "local Pydantic validation only",
    }
    return {
        "configuration": dict(candidate),
        "valid": _is_valid(candidate),
        "measurements": measurements,
        "activation_eligible": False,
    }


# 1. 输入：调用方传入的 candidate_file。
# 2. 逻辑：组装评测、数据集或命令结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, Any]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def build_report(candidate_file: Path) -> dict[str, Any]:
    seed, space = load_candidate_space(candidate_file)
    schedule = build_schedule(space, seed=seed)
    report = {
        "report_schema_version": "1",
        "created_at": datetime.now(UTC).isoformat(),
        "candidate_file": str(candidate_file).replace("\\", "/"),
        "candidate_file_sha256": hashlib.sha256(candidate_file.read_bytes()).hexdigest(),
        "pairwise_seed": seed,
        "candidate_count": len(schedule),
        "results": [evaluate_candidate(candidate) for candidate in schedule],
        "activation_recommendation": "blocked_pending_complete_fault_injection_measurements",
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    report["report_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return report


# 1. 输入：调用方传入的 report、output_dir。
# 2. 逻辑：写入受控的报告或输出文件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Path；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def write_report(report: Mapping[str, Any], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = output_dir / f"{timestamp}.json"
    target.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    args = parse_args()
    report = build_report(args.candidates)
    if args.write_report:
        print(write_report(report, args.output_dir))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
