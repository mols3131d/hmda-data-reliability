"""HMDA Bronze partition row의 atomic compare-and-replace 적재."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple, cast

import duckdb

from hmda_reliability.data_platform.duckdb import (
    DuckDBConnectionManager,
    DuckDBMutationLockError,
    database_mutation_lock,
    ensure_schema,
    table_row_count,
)
from hmda_reliability.data_platform.sql import qualify_table_name, quote_identifier
from hmda_reliability.hmda_data.errors import HMDADataLoadError, HMDAStalePartitionError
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
from hmda_reliability.hmda_data.ingestion.identity import (
    PartitionContentIdentity,
    partition_content_identity,
    partition_max_ingested_at,
)

_STAGING_TABLE = "__hmda_loans_partition_stage"
_BRONZE_PROVENANCE_COLUMNS = frozenset(
    {"source_file", "source_file_name", "source_year", "ingested_at"}
)


class _SourceFileClause(NamedTuple):
    """선택적 source_file_name SQL WHERE 절과 바인딩 파라미터."""

    clause: str
    params: list[str]


def load_hmda_loans_partition(
    connection: duckdb.DuckDBPyConnection | str | Path,
    source_paths: Sequence[str | Path],
    source_year: int,
    *,
    source_file: str | None = None,
    table_name: str = HMDA_LOANS_TABLE,
    expected_identity: PartitionContentIdentity | None = None,
    expected_max_ingested_at: datetime | None = None,
    preserve_source_metadata: bool = False,
) -> int:
    """한 ``source_year``/optional file scope를 교체하고 최종 row count를 반환한다.

    ``connection``이 파일 경로면 공통 mutation lock 안에서 연결을 열고 닫는다.
    이미 열린 파일 연결을 넘기는 호출자는 연결을 열기 전부터 닫을 때까지
    공통 mutation lock을 유지해야 한다.

    Target schema와 빈 table은 필요하면 staging validation 전에 생성된다.
    기존 partition row는 staging의 required columns와 non-empty 조건을 통과한
    뒤에만 교체된다. Expected content identity 또는 max ingestion timestamp가
    있으면 비교와 delete/insert를 같은 transaction에서 수행하며 mismatch 시 기존
    partition row는 변경하지 않는다. ``preserve_source_metadata=True``이면 input의
    source tracking fields를 재계산하지 않는다.
    """

    paths = validate_source_paths(source_paths)
    try:
        database_path, owns_connection = resolve_ingestion_target(connection)
        connection_context = (
            DuckDBConnectionManager(database_path)
            if owns_connection
            else nullcontext(cast(duckdb.DuckDBPyConnection, connection))
        )
        # 동시 실행 시 파티션 교체 경쟁을 방지하기 위해 DB 뮤테이션 락을 획득한다.
        with (
            database_mutation_lock(database_path),
            connection_context as db_connection,
        ):
            _ensure_hmda_loans_table(
                db_connection,
                paths,
                table_name,
                preserve_source_metadata=preserve_source_metadata,
            )
            _overwrite_hmda_loans_partition(
                connection=db_connection,
                source_paths=paths,
                source_year=source_year,
                source_file=source_file,
                table_name=table_name,
                expected_identity=expected_identity,
                expected_max_ingested_at=expected_max_ingested_at,
                preserve_source_metadata=preserve_source_metadata,
            )
            row_count = _partition_row_count(
                db_connection,
                table_name=table_name,
                source_year=source_year,
                source_file=source_file,
            )
    except DuckDBMutationLockError as exc:
        context = {
            "table_name": table_name,
            "source_year": source_year,
            "source_file": source_file,
        }
        msg = "HMDA 파티션 mutation lock에 실패했습니다."
        raise HMDADataLoadError(msg, context=context) from exc
    except duckdb.Error as exc:
        context = {
            "table_name": table_name,
            "source_year": source_year,
            "source_file": source_file,
        }
        msg = "HMDA 파티션 테이블 초기화에 실패했습니다."
        raise HMDADataLoadError(msg, context=context) from exc

    _LOGGER.debug(
        "HMDA 파티션 적재 완료",
        extra={
            "table_name": table_name,
            "source_year": source_year,
            "source_file": source_file,
            "expected_identity_digest": (
                expected_identity.digest if expected_identity is not None else None
            ),
            "expected_max_ingested_at": (
                expected_max_ingested_at.isoformat()
                if expected_max_ingested_at is not None
                else None
            ),
            "row_count": row_count,
        },
    )
    return row_count


def _ensure_hmda_loans_table(
    connection: duckdb.DuckDBPyConnection,
    source_paths: Sequence[Path],
    table_name: str,
    *,
    preserve_source_metadata: bool,
) -> None:
    """Source shape를 사용해 비어 있는 target table과 schema를 보장한다."""

    ensure_schema(connection, table_schema_name(table_name))
    qualified_table = qualify_table_name(table_name)
    query = source_union_sql(
        source_paths,
        preserve_source_metadata=preserve_source_metadata,
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {qualified_table} AS
        SELECT *
        FROM ({query})
        WHERE false
        """,
        [path.as_posix() for path in source_paths],
    )


def _overwrite_hmda_loans_partition(
    *,
    connection: duckdb.DuckDBPyConnection,
    source_paths: Sequence[Path],
    source_year: int,
    source_file: str | None,
    table_name: str,
    expected_identity: PartitionContentIdentity | None,
    expected_max_ingested_at: datetime | None,
    preserve_source_metadata: bool,
) -> None:
    """Source scope를 staging에서 검증한 뒤 target partition row를 교체한다."""

    try:
        _create_staging_table(
            connection=connection,
            source_paths=source_paths,
            source_year=source_year,
            source_file=source_file,
            preserve_source_metadata=preserve_source_metadata,
        )
        validate_source_required_columns(connection, source_paths)
        _validate_staging_rows(
            connection=connection,
            table_name=table_name,
            source_year=source_year,
            source_file=source_file,
            preserve_source_metadata=preserve_source_metadata,
        )
        _replace_partition_in_transaction(
            connection=connection,
            table_name=table_name,
            source_year=source_year,
            source_file=source_file,
            expected_identity=expected_identity,
            expected_max_ingested_at=expected_max_ingested_at,
        )
    except HMDAStalePartitionError:
        raise
    except duckdb.Error as exc:
        context = _partition_context(table_name, source_year, source_file)
        msg = "HMDA 파티션 적재에 실패했습니다."
        raise HMDADataLoadError(msg, context=context) from exc
    finally:
        # 임시 테이블 정리 실패가 원래 적재 결과나 예외를 덮지 않게 한다.
        with suppress(duckdb.Error):
            connection.execute(
                f"DROP TABLE IF EXISTS {quote_identifier(_STAGING_TABLE)}"
            )


def _partition_row_count(
    connection: duckdb.DuckDBPyConnection,
    *,
    table_name: str,
    source_year: int,
    source_file: str | None,
) -> int:
    """적재된 source_year/source_file 파티션 행 수를 반환한다."""

    file_filter = _source_file_filter(source_file)
    result = connection.execute(
        f"""
        SELECT count(*)
        FROM {qualify_table_name(table_name)}
        WHERE source_year = ?
        {file_filter.clause}
        """,
        [source_year, *file_filter.params],
    ).fetchone()
    if result is None:
        context = _partition_context(table_name, source_year, source_file)
        msg = "HMDA 파티션 행 수를 조회할 수 없습니다."
        raise HMDADataLoadError(msg, context=context)
    return int(result[0])


def _create_staging_table(
    *,
    connection: duckdb.DuckDBPyConnection,
    source_paths: Sequence[Path],
    source_year: int,
    source_file: str | None,
    preserve_source_metadata: bool,
) -> None:
    file_filter = _source_file_filter(source_file)
    source_query = source_union_sql(
        source_paths,
        preserve_source_metadata=preserve_source_metadata,
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE {quote_identifier(_STAGING_TABLE)} AS
        SELECT *
        FROM ({source_query})
        WHERE source_year = ?
        {file_filter.clause}
        """,
        [
            *map(Path.as_posix, source_paths),
            source_year,
            *file_filter.params,
        ],
    )


def _validate_staging_rows(
    *,
    connection: duckdb.DuckDBPyConnection,
    table_name: str,
    source_year: int,
    source_file: str | None,
    preserve_source_metadata: bool,
) -> None:
    validate_required_columns(connection, _STAGING_TABLE)
    if preserve_source_metadata:
        _validate_preserved_metadata(connection, table_name)
    source_row_count = table_row_count(connection, _STAGING_TABLE)
    if source_row_count == 0:
        context = _partition_context(table_name, source_year, source_file)
        msg = "HMDA 소스 파티션에 적재할 행이 없습니다."
        raise HMDADataLoadError(msg, context=context)


def _validate_preserved_metadata(
    connection: duckdb.DuckDBPyConnection,
    table_name: str,
) -> None:
    staging_schema = _table_schema(connection, _STAGING_TABLE)
    staging_columns = {name for name, _ in staging_schema}
    missing_metadata = sorted(_BRONZE_PROVENANCE_COLUMNS - staging_columns)
    if missing_metadata:
        msg = "Metadata-preserving candidate에 Bronze provenance가 없습니다."
        raise HMDADataLoadError(
            msg,
            context={"missing_metadata": missing_metadata},
        )
    target_schema = _table_schema(connection, table_name)
    if staging_schema != target_schema:
        msg = "Metadata-preserving candidate schema가 target과 호환되지 않습니다."
        raise HMDADataLoadError(
            msg,
            context={
                "staging_schema": staging_schema,
                "target_schema": target_schema,
            },
        )


def _table_schema(
    connection: duckdb.DuckDBPyConnection,
    table_name: str,
) -> list[tuple[str, str]]:
    return [
        (str(row[0]), str(row[1]))
        for row in connection.execute(
            f"DESCRIBE {qualify_table_name(table_name)}"
        ).fetchall()
    ]


def _replace_partition_in_transaction(
    *,
    connection: duckdb.DuckDBPyConnection,
    table_name: str,
    source_year: int,
    source_file: str | None,
    expected_identity: PartitionContentIdentity | None,
    expected_max_ingested_at: datetime | None,
) -> None:
    """Expected compound state와 partition replacement를 transaction으로 묶는다."""

    connection.execute("BEGIN TRANSACTION")
    try:
        if expected_identity is not None:
            actual_identity = partition_content_identity(
                connection,
                table_name=table_name,
                source_year=source_year,
                source_file=source_file,
            )
            if actual_identity != expected_identity:
                context = {
                    **_partition_context(table_name, source_year, source_file),
                    "expected_identity": expected_identity.model_dump(),
                    "actual_identity": actual_identity.model_dump(),
                }
                raise HMDAStalePartitionError(
                    "HMDA target partition이 stale state입니다.", context=context
                )
        if expected_max_ingested_at is not None:
            normalized_expected = _normalize_timestamp(expected_max_ingested_at)
            actual_freshness = partition_max_ingested_at(
                connection,
                table_name=table_name,
                source_year=source_year,
                source_file=source_file,
            )
            if actual_freshness != normalized_expected:
                context = {
                    **_partition_context(table_name, source_year, source_file),
                    "expected_max_ingested_at": normalized_expected.isoformat(),
                    "actual_max_ingested_at": (
                        actual_freshness.isoformat()
                        if actual_freshness is not None
                        else None
                    ),
                }
                raise HMDAStalePartitionError(
                    "HMDA target partition이 stale temporal state입니다.",
                    context=context,
                )
        _replace_partition_rows(
            connection=connection,
            table_name=table_name,
            source_year=source_year,
            source_file=source_file,
        )
        connection.execute("COMMIT")
    except (HMDAStalePartitionError, duckdb.Error):
        connection.execute("ROLLBACK")
        raise


def _normalize_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _replace_partition_rows(
    *,
    connection: duckdb.DuckDBPyConnection,
    table_name: str,
    source_year: int,
    source_file: str | None,
) -> None:
    file_filter = _source_file_filter(source_file)
    connection.execute(
        f"""
        DELETE FROM {qualify_table_name(table_name)}
        WHERE source_year = ?
        {file_filter.clause}
        """,
        [source_year, *file_filter.params],
    )
    connection.execute(
        f"""
        INSERT INTO {qualify_table_name(table_name)} BY NAME
        SELECT *
        FROM {quote_identifier(_STAGING_TABLE)}
        """,
    )


def _source_file_filter(source_file: str | None) -> _SourceFileClause:
    """선택적 source_file 조건과 대응하는 바인딩 값을 함께 반환한다."""

    if source_file is None:
        return _SourceFileClause(clause="", params=[])
    return _SourceFileClause(clause="AND source_file_name = ?", params=[source_file])


def _partition_context(
    table_name: str,
    source_year: int,
    source_file: str | None,
) -> dict[str, object]:
    return {
        "table_name": table_name,
        "source_year": source_year,
        "source_file": source_file,
    }
