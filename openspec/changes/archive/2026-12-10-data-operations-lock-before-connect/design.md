---
type: openspec-spec-driven-tdd-design
category: design
title: Lock-Before-Connect Ownership Boundary
description: file-based DuckDB 진입점이 Path | str 타깃에서 database_mutation_lock 내부에 DuckDBConnectionManager를 소유하면서 기존 caller-owned DuckDBPyConnection 호환성을 유지한다.
---

## Technical Delta

### D1. Dual-target boundary (`DuckDBPyConnection | str | Path`) on public loaders and backfill executor

- **Decision:** `load_hmda_loans()`, `load_hmda_loans_partition()`, `ApprovalBackfillValidator`, `execute_approved_backfill()`의 첫 번째 타깃 인자 타입을 `duckdb.DuckDBPyConnection | str | Path`로 확장한다. `str | Path`를 전달받으면(단 `":memory:"`는 `None`으로 정규화) `database_mutation_lock(path)` 내부에서 `DuckDBConnectionManager(path)`를 열고 닫는다. `duckdb.DuckDBPyConnection`을 전달받으면 기존 `current_database_path(connection)` 기반 lock과 호출자 연결 수명(`:memory:` staging, 기존 unit/component 테스트, `reliability_ai` mock/in-memory 호출자)을 그대로 유지한다.
- **Rationale:** 별도 병렬 함수 쌍(`*_database`)을 추가하면 `runner.py`, `evaluation/*`, `reliability_ai` 호출자 정합성이 이원화되고 `#294`의 `full_load.py` 변경 표면이 불필요하게 늘어난다. 기존 첫 번째 위치 인자 호환을 유지한 채 파일 DB 호출부(`load_raw_data`, `evaluation/*`, E2E)를 `Path` 전달로 전환하면 `#302` 호출자(`execute_delegated_task`)의 시그니처와 기존 mock 계약도 깨지지 않는다.
- **Trade-off:** `:memory:` 외의 파일 기반 `DuckDBPyConnection`을 직접 넘기는 레거시 테스트 경로는 계속 허용하되, 모든 프로젝트 내부 file-DB 호출부는 `Path` 전달을 표준으로 사용한다.

### Boundary Changes

| Boundary | Owns | Does Not Own |
| --- | --- | --- |
| `hmda_data.ingestion` (`full_load.py`, `partition.py`, `_common.py`) | `str \| Path` 타깃 시 `database_mutation_lock` → `DuckDBConnectionManager` 수명 및 `HMDADataLoadError` 변환 | `#294` `source_year` 검증 규칙 또는 validation-after-replacement 순서 변경 |
| `data_operations.runner.load_raw_data` | `discover_hmda_files` 후 `request.database_path`를 `load_hmda_loans_partition`에 직접 위임(사전 연결 open 제거) | `DataOperationRequest` 스키마 또는 `#283` env 분리 |
| `reliability.remediation.recovery.executor` | `_ensure_approved` 이후 `str \| Path` 타깃 시 `database_mutation_lock` → `DuckDBConnectionManager` 수명과 post-commit close/unlock 오류의 `completed_result` 보존 | `ApprovedBackfillRequest` 필드 확장이나 `reliability_ai` 위임 정책 변경 |
