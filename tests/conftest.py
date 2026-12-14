from __future__ import annotations

import sys
from pathlib import Path

# from _pytest.mark.expression import Expression
# from _pytest.mark.structures import MarkMatcher

sys.path.insert(0, str(Path(__file__).parent))

from support.loaders import resolver  # noqa: F401


def pytest_configure(config):
    if not config.getoption("-m"):
        config.option.markexpr = "not manual and not agent"


def pytest_collection_modifyitems(config, items):
    # -m all | -m manual |
    if markexpr := config.getoption("-m"):
        # expr = Expression.compile(markexpr)
        if "manual" not in markexpr:
            config.option.markexpr = f"{config.option.markexpr} and not manual"

        if "agent" not in markexpr:
            config.option.markexpr = f"{config.option.markexpr} and not agent"

        if markexpr == "all":
            config.option.markexpr = ""
