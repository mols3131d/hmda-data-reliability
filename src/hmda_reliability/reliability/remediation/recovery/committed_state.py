"""커밋 여부를 독립적으로 확인하고 자원 정리 중에도 근거를 보존한다."""

from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

import duckdb

from hmda_reliability.data_platform.sql import quote_identifier
from hmda_reliability.reliability.errors import (
    BackfillValidationError,
    SchemaRecoveryValidationError,
)


@contextmanager
def committed_state_reader(
    connection: duckdb.DuckDBPyConnection, database_path: Path | None
) -> Generator[duckdb.DuckDBPyConnection]:
    """미커밋 변경이 보이지 않는 별도 연결에서 같은 DB를 선택한다."""
    try:
        selected = connection.execute("SELECT current_database()").fetchone()
    except duckdb.ConnectionException:
        if database_path is None:
            raise
        # 끊긴 파일 연결을 다시 열 때 없는 DB를 새로 만들지 않는다.
        with duckdb.connect(database_path, read_only=True) as reader:
            yield reader
        return

    if selected is None:
        raise duckdb.IOException("복구 대상 database를 확인할 수 없습니다.")
    with connection.cursor() as reader:
        # cursor는 원래 연결에서 USE로 선택한 ATTACH 별칭을 계승하지 않는다.
        reader.execute(f"USE {quote_identifier(str(selected[0]))}")
        yield reader


@contextmanager
def preserve_failure_on_cleanup[T](resource: AbstractContextManager[T]) -> Generator[T]:
    """정리 오류가 도메인의 커밋 판정과 최초 실패 원인을 덮지 않도록 한다."""
    failure = None
    try:
        with resource as value:
            try:
                yield value
            except (BackfillValidationError, SchemaRecoveryValidationError) as exc:
                failure = exc
                raise
    except (OSError, duckdb.Error) as cleanup:
        if failure is None:
            raise
        failure.context["cleanup_error"] = str(cleanup)
        raise failure from failure.__cause__
