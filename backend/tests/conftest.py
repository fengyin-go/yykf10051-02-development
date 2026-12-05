# 测试隔离：使用独立临时数据库，每个用例前重置为种子数据。
import copy
import os
import tempfile

os.environ["WORKBENCH_DB"] = os.path.join(
    tempfile.mkdtemp(prefix="workbench-test-"), "test.sqlite3")

import pytest

from app.seed import SEED_ROWS
from app.store import store


@pytest.fixture(autouse=True)
def reset_modules():
    for module in store.module_names():
        with store.edit(module):
            rows = store.rows(module)
            rows.clear()
            rows.extend(copy.deepcopy(SEED_ROWS.get(module, [])))
    yield
