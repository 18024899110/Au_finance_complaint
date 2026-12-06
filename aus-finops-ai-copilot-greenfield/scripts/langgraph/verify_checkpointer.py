"""Verify the Worker checkpoint identity without exposing database credentials or Case content."""

from __future__ import annotations

import argparse
import asyncio
import os
from importlib import import_module
from uuid import uuid4

from apps.worker.worker.runtime.checkpointer import (
    ApprovedCheckpointerDependency,
    PostgresCheckpointerConfig,
    PostgresCheckpointerFactory,
    checkpoint_connection_url,
    require_approved_checkpointer,
)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url-env", default="CHECKPOINTER_WORKER_DATABASE_URL")
    parser.add_argument("--schema", default="langgraph_checkpoint")
    parser.add_argument("--langgraph-version", required=True)
    parser.add_argument("--postgres-saver-version", required=True)
    return parser.parse_args()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def main() -> int:
    args = parse_args()
    database_url = os.environ.get(args.database_url_env)
    if database_url is None:
        raise RuntimeError(f"{args.database_url_env} is required")
    dependency = ApprovedCheckpointerDependency(
        langgraph_version=args.langgraph_version,
        postgres_saver_version=args.postgres_saver_version,
    )
    require_approved_checkpointer(dependency)
    config = PostgresCheckpointerConfig(database_url=database_url, schema=args.schema)
    factory = PostgresCheckpointerFactory(
        config=config,
        dependency=dependency,
    )
    graph_module = import_module("langgraph.graph")
    graph_builder = graph_module.StateGraph(dict)

    # 1. 输入：调用方传入的 _。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, bool]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    async def checkpoint_probe(_: dict[str, object]) -> dict[str, bool]:
        return {"verified": True}

    graph_builder.add_node("checkpoint_probe", checkpoint_probe)
    graph_builder.add_edge(graph_module.START, "checkpoint_probe")
    graph_builder.add_edge("checkpoint_probe", graph_module.END)
    thread_id = f"checkpoint-verification-{uuid4()}"
    checkpoint_config = {"configurable": {"thread_id": thread_id}}
    async with factory.open() as saver:
        graph = graph_builder.compile(checkpointer=saver)
        result = await graph.ainvoke({}, checkpoint_config, durability="sync")
        if result.get("verified") is not True or await saver.aget_tuple(checkpoint_config) is None:  # type: ignore[attr-defined]
            raise RuntimeError("Worker checkpoint write/read verification failed")
        await saver.adelete_thread(thread_id)  # type: ignore[attr-defined]
        if await saver.aget_tuple(checkpoint_config) is not None:  # type: ignore[attr-defined]
            raise RuntimeError("Worker checkpoint delete verification failed")
    psycopg = import_module("psycopg")
    connection_type = psycopg.AsyncConnection
    async with await connection_type.connect(checkpoint_connection_url(config)) as connection:
        async with connection.cursor() as cursor:
            try:
                await cursor.execute("SELECT 1 FROM public.cases LIMIT 1")
            except Exception:
                pass
            else:
                raise RuntimeError("Worker checkpoint identity must not read public.cases")
    print("Worker checkpoint permission verification completed")
    return 0


if __name__ == "__main__":
    if os.name == "nt":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            raise SystemExit(runner.run(main()))
    raise SystemExit(asyncio.run(main()))
