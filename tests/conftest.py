import os
from pathlib import Path

import pytest

from vah.engine_registry import read_tools


@pytest.fixture
def formal_tools():
    profile = os.environ.get("VAH_TEST_BEND_TOOLS")
    if not profile:
        pytest.skip("set VAH_TEST_BEND_TOOLS to the pinned tools profile")
    return read_tools(Path(profile))
