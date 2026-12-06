"""Run an explicit, non-activating OpenAI embedding connectivity probe.

The probe sends one fixed synthetic string only after an operator opts into network access. It
does not read Gold Set query text, write Milvus, select a configuration, or produce activation
evidence. Its optional output is content-free and belongs under ignored private artifacts.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter

from packages.evaluation.protocol.validation import load_protocol
from packages.retrieval.openai_embedding import (
    TEXT_EMBEDDING_3_LARGE,
    EmbeddingProviderUnavailable,
    OpenAIEmbeddingProvider,
)

SYNTHETIC_PROBE_TEXT = "Evaluation connectivity probe. This text contains no customer or case data."
DEFAULT_PROTOCOL = Path("artifacts/evaluation/plan01-experiment-protocol-v1.json")
DEFAULT_OUTPUT_DIR = Path("artifacts/private/embedding-probes")
DEFAULT_ENV_FILE = Path(".env")
LOCAL_ENVIRONMENT_KEYS = frozenset({"OPENAI_API_KEY", "OPENAI_BASE_URL"})


@dataclass(frozen=True, slots=True)
class ProbeResult:
    status: str
    model: str
    dimension: int
    protocol_hash: str
    elapsed_milliseconds: int | None
    reason_code: str | None
    activation_eligible: bool = False


ProviderFactory = Callable[[str, int], OpenAIEmbeddingProvider]


# 1. 输入：调用方传入的 argv。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dimension", type=int, required=True, choices=(1024, 3072))
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--confirm-network", action="store_true")
    parser.add_argument("--write-private-result", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    return parser.parse_args(argv)


# 1. 输入：调用方传入的 configuration_version、dimension。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OpenAIEmbeddingProvider；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _provider_factory(configuration_version: str, dimension: int) -> OpenAIEmbeddingProvider:
    return OpenAIEmbeddingProvider.from_environment(
        configuration_version=configuration_version,
        expected_dimension=dimension,
        request_timeout_seconds=30.0,
    )


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_local_provider_environment(path: Path) -> None:
    """Load only local provider settings without printing their values or overwriting process values."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", maxsplit=1)
        key = key.strip()
        if key in LOCAL_ENVIRONMENT_KEYS:
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


# 1. 输入：调用方传入的 protocol_path、dimension。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _candidate_dimension_is_registered(protocol_path: Path, dimension: int) -> str:
    protocol = load_protocol(protocol_path)
    candidate_path = protocol_path.parent / "plan01-candidate-space-v1.json"
    if hashlib.sha256(candidate_path.read_bytes()).hexdigest() != protocol.approved_candidate_space_ref.sha256:
        raise ValueError("candidate_space_hash_mismatch")
    candidate_space = json.loads(candidate_path.read_text(encoding="utf-8"))
    dimensions = candidate_space.get("approved_model_candidates", {}).get("embedding_dimension")
    if not isinstance(dimensions, list) or dimension not in dimensions:
        raise ValueError("embedding_dimension_not_in_registered_candidate_space")
    return protocol.protocol_hash


# 1. 输入：调用方传入的 dimension、protocol_path、confirm_network、provider_factory。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ProbeResult；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run_probe(
    *,
    dimension: int,
    protocol_path: Path,
    confirm_network: bool,
    provider_factory: ProviderFactory = _provider_factory,
) -> ProbeResult:
    protocol_hash = _candidate_dimension_is_registered(protocol_path, dimension)
    if not confirm_network:
        return ProbeResult(
            status="not_run",
            model=TEXT_EMBEDDING_3_LARGE,
            dimension=dimension,
            protocol_hash=protocol_hash,
            elapsed_milliseconds=None,
            reason_code="network_confirmation_required",
        )
    configuration_version = f"plan01-embedding-probe-d{dimension}"
    try:
        provider = provider_factory(configuration_version, dimension)
    except EmbeddingProviderUnavailable as error:
        return ProbeResult(
            status="not_run",
            model=TEXT_EMBEDDING_3_LARGE,
            dimension=dimension,
            protocol_hash=protocol_hash,
            elapsed_milliseconds=None,
            reason_code=str(error),
        )
    started = perf_counter()
    try:
        vector = await provider.embed(text=SYNTHETIC_PROBE_TEXT, config_version=configuration_version)
    except EmbeddingProviderUnavailable as error:
        return ProbeResult(
            status="failed",
            model=TEXT_EMBEDDING_3_LARGE,
            dimension=dimension,
            protocol_hash=protocol_hash,
            elapsed_milliseconds=round((perf_counter() - started) * 1000),
            reason_code=str(error),
        )
    finally:
        await provider.aclose()
    if len(vector) != dimension:
        return ProbeResult(
            status="failed",
            model=TEXT_EMBEDDING_3_LARGE,
            dimension=dimension,
            protocol_hash=protocol_hash,
            elapsed_milliseconds=round((perf_counter() - started) * 1000),
            reason_code="embedding_dimension_mismatch",
        )
    return ProbeResult(
        status="passed",
        model=TEXT_EMBEDDING_3_LARGE,
        dimension=dimension,
        protocol_hash=protocol_hash,
        elapsed_milliseconds=round((perf_counter() - started) * 1000),
        reason_code=None,
    )


# 1. 输入：调用方传入的 result、output_dir。
# 2. 逻辑：写入受控的报告或输出文件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Path；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def write_private_result(*, result: ProbeResult, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = asdict(result)
    payload["result_sha256"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    target = output_dir / f"embedding-probe-{result.dimension}.json"
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


# 1. 输入：调用方传入的 argv。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        load_local_provider_environment(args.env_file)
        result = asyncio.run(
            run_probe(
                dimension=args.dimension,
                protocol_path=args.protocol,
                confirm_network=args.confirm_network,
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"status": "not_run", "reason_code": str(error)}))
        return 2
    if args.write_private_result:
        print(write_private_result(result=result, output_dir=args.output_dir))
    else:
        print(json.dumps(asdict(result), sort_keys=True))
    return 0 if result.status in {"passed", "not_run"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
