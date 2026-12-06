import pytest

from apps.milvus_worker.process import MilvusWorkerNotConfigured, run_milvus_worker


def test_process_is_fail_closed_until_runtime_gates_are_satisfied() -> None:
    with pytest.raises(MilvusWorkerNotConfigured, match="approved index configuration"):
        run_milvus_worker()
