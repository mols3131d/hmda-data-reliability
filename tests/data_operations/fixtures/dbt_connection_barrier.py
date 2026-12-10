"""Pause a real dbt-duckdb connection until the competing writer reaches its lock."""

from __future__ import annotations

import os
import time
from pathlib import Path

from dbt.adapters.duckdb.plugins import BasePlugin
from duckdb import DuckDBPyConnection


class Plugin(BasePlugin):
    def configure_connection(self, conn: DuckDBPyConnection) -> None:
        barrier = Path(os.environ["HMDA_TEST_DBT_BARRIER"])
        conn.execute("SELECT count(*) FROM raw.hmda_loans")
        (barrier / "connected").touch()
        deadline = time.monotonic() + 30
        while not (barrier / "release").exists():
            if time.monotonic() >= deadline:
                msg = "Timed out waiting to release the live dbt connection"
                raise TimeoutError(msg)
            time.sleep(0.02)
