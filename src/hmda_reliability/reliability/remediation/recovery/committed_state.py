"""커밋 응답을 받지 못한 경우에만 사용하는 독립 DuckDB 연결."""

from pathlib import Path

import duckdb


def committed_state_reader(
    connection: duckdb.DuckDBPyConnection, database_path: Path | None
) -> duckdb.DuckDBPyConnection:
    """대상 잠금 안에서 미커밋 변경이 보이지 않는 별도 연결을 연다."""
    try:
        return connection.cursor()
    except duckdb.ConnectionException:
        if database_path is None:
            raise
        # 끊긴 파일 연결을 다시 열 때 없는 DB를 새로 만들지 않는다.
        return duckdb.connect(database_path, read_only=True)
