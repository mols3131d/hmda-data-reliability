"""HMDA 원천 전체를 target Bronze table로 교체하는 full-load path."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import cast

import duckdb

from hmda_reliability.data_platform.duckdb import (
    DuckDBConnectionManager,
    DuckDBMutationLockError,
    database_mutation_lock,
    ensure_schema,
    table_row_count,
)
from hmda_reliability.data_platform.sql import qualify_table_name
from hmda_reliability.hmda_data.errors import HMDADataLoadError, HMDADataValidationError
from hmda_reliability.hmda_data.ingestion._common import (
    _LOGGER,
    HMDA_LOANS_TABLE,
    resolve_ingestion_target,
    validate_required_columns,
    validate_source_required_columns,
)
from hmda_reliability.hmda_data.ingestion._source_query import (
    source_union_sql,
    table_schema_name,
    validate_source_paths,
)


def load_hmda_loans(
    connection: duckdb.DuckDBPyConnection | str | Path,
    source_paths: Sequence[str | Path],
    *,
    table_name: str = HMDA_LOANS_TABLE,
) -> int:
    """모든 source로 target table을 교체하고 최종 row count를 반환한다.

    ``connection``이 파일 경로면 공통 mutation lock 안에서 연결을 열고 닫는다.
    이미 열린 파일 연결을 넘기는 호출자는 연결을 열기 전부터 닫을 때까지
    공통 mutation lock을 유지해야 한다.

    Append가 아니라 ``CREATE OR REPLACE TABLE``을 사용하므로 같은
    input의 재실행은 중복 row를 만들지 않는다. 필수 컬럼 검증은 table 교체 뒤
    수행되므로 validation 실패 시에도 새 target table이 남을 수 있다. DuckDB
    read/write 실패는 ``HMDADataLoadError``로 변환하고 ``HMDADataValidationError``는
    그대로 노출한다.
    """

    paths = validate_source_paths(source_paths)
    try:
        database_path, owns_connection = resolve_ingestion_target(connection)
        connection_context = (
            DuckDBConnectionManager(database_path)
            if owns_connection
            else nullcontext(cast(duckdb.DuckDBPyConnection, connection))
        )
        with (
            database_mutation_lock(database_path),
            connection_context as db_connection,
        ):
            _create_hmda_loans_table(db_connection, paths, table_name=table_name)
            validate_required_columns(db_connection, table_name)
            validate_source_required_columns(db_connection, paths)
            qualified_table = qualify_table_name(table_name)
            invalid_source = db_connection.execute(
                f"""
                SELECT source_file FROM {qualified_table}
                WHERE source_year IS NULL LIMIT 1
                """
            ).fetchone()
            if invalid_source is not None:
                msg = "HMDA 원천 데이터에 NULL source_year가 있습니다."
                context = {"table_name": table_name, "source_path": invalid_source[0]}
                raise HMDADataValidationError(msg, context=context)
            row_count = table_row_count(db_connection, table_name)
            _LOGGER.debug(
                "HMDA 원천 적재 완료",
                extra={
                    "table_name": table_name,
                    "source_count": len(paths),
                    "row_count": row_count,
                },
            )
            return row_count
    except HMDADataLoadError:
        raise
    except DuckDBMutationLockError as exc:
        context = {"table_name": table_name}
        msg = f"HMDA 원천 데이터 mutation lock에 실패했습니다: table={table_name}"
        raise HMDADataLoadError(msg, context=context) from exc
    except duckdb.Error as exc:
        context = {
            "table_name": table_name,
            "source_paths": [str(path) for path in paths],
        }
        _LOGGER.exception("HMDA 원천 적재 실패", extra=context)
        msg = f"HMDA 원천 데이터 적재에 실패했습니다: table={table_name}"
        raise HMDADataLoadError(msg, context=context) from exc


def _create_hmda_loans_table(
    connection: duckdb.DuckDBPyConnection,
    source_paths: Sequence[Path],
    *,
    table_name: str = HMDA_LOANS_TABLE,
) -> None:
    ensure_schema(connection, table_schema_name(table_name))
    qualified_table = qualify_table_name(table_name)
    query = source_union_sql(source_paths)
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {qualified_table} AS
        {query}
        """,
        [path.as_posix() for path in source_paths],
    )
