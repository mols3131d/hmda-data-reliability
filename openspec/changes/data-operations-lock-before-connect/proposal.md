---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Serialize DuckDB Connection Lifecycle Inside Mutation Lock
description: 파일 기반 DuckDB의 적재·원시 스테이지·파티션 복구 진입점이 공통 mutation lock을 먼저 획득한 뒤 연결을 열고 닫은 뒤 해제하도록 소유권을 통합한다.
---

## Why

현재 `load_raw_data()`, `load_hmda_loans*()`의 파일 DB 호출 경로, 그리고 `execute_approved_backfill()`은 대상 DuckDB 연결을 먼저 연 뒤 `database_mutation_lock`을 획득한다. 이 순서에서는 별도 프로세스가 이미 DuckDB를 점유 중일 때 `database_mutation_lock` 대기에 진입하기 전에 `duckdb.IOException`으로 즉시 실패하며, `run_dbt_build`나 `execute_approved_schema_recovery`처럼 lock을 먼저 잡는 경로와 교차할 때 lock-order inversion이 발생한다.

## What Changes

- `load_raw_data()` 및 파일 DB 대상의 `load_hmda_loans()` / `load_hmda_loans_partition()`이 `database_mutation_lock` 획득 → DuckDB 연결 open → 작업 → 연결 close → lock 해제 순서로 실행되도록 경계를 정리한다.
- `ApprovalBackfillValidator`와 `execute_approved_backfill()`이 파일 DB 경로 대상에서 schema recovery와 동일하게 승인·제안 검증 이후 `lock → connect → work → close → unlock`을 소유하도록 확장하고, 평가 및 복구 호출부를 정렬한다.
- `:memory:` 및 기존 caller-owned connection 테스트·호출자 호환성과 실패·rollback·replay·typed error 계약을 유지한다.
- 별도 프로세스(`spawn`) 간 동시 적재·dbt·복구 경합 및 실패·rollback·재시도 회귀 테스트를 추가한다.

## Boundaries

- **In Scope:** `data_operations` raw load, `hmda_data` ingestion path/connection 경계, `reliability` partition backfill executor 및 평가 호출부 정렬, `reliability_ai` 동일 경계 호출자 호환성 확인, 별도 프로세스 동시성 및 rollback/retry 회귀 검증.
- **Out of Scope:** `#294` `source_year` provenance 검증, `#283` `HMDA_RELIABILITY_SOURCE_YEAR` 분리, `#293`·`#295` 탐지 규칙 수정, `#302` LLMOps 재설계, lock-file `O_NOFOLLOW`/hardening, 운영 DB 실행.

## Capabilities

### Modified Capabilities

#### `data-operations-stage-execution`

- `load_raw_data`가 파일 기반 DuckDB 연결을 열기 전에 공통 database mutation lock을 획득하고 연결 종료 후 lock을 해제한다.

#### `hmda-data-ingestion`

- Database path 대상의 HMDA full-load와 partition replacement가 연결 open 전 mutation lock을 획득하고 연결 close 후 lock을 해제하며 기존 connection-owned 및 validation-after-replacement 계약을 유지한다.

#### `reliability-recovery-backfill`

- Database path 대상의 approved partition backfill이 사전 승인 검증 뒤 mutation lock을 획득하고 연결 open/close를 lock 내부에서 수행하며 replay·rollback·typed error 계약을 유지한다.

## Impact

- `src/hmda_reliability/data_operations/runner.py`, `src/hmda_reliability/hmda_data/ingestion/`, `src/hmda_reliability/reliability/remediation/recovery/executor.py`, `src/hmda_reliability/reliability/evaluation/*.py`
- `execute_delegated_task`(`reliability_ai`)는 기존 2-인자 `execute_approved_backfill(target, request)` 경계를 통해 `:memory:` 연결과 database path를 모두 호환한다.
