---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Serialize DuckDB Connections Inside Mutation Lock
description: raw load, HMDA ingestion, partition backfill의 lock-before-connect 경계와 별도 프로세스 동시성·복구 회귀 검증을 구현한다.
tasks_completed: 0
tasks_total: 4
---

## Tasks

- [ ] `hmda_data.ingestion`과 `data_operations.runner.load_raw_data`의 `lock → connect → work → close → unlock` 경계를 구현한다.
  - **Covers:** `Serialized raw database mutation`, `Serialized managed Bronze mutation`.
  - **Test first:** `tests/data_operations/test_dbt_runner.py` 및 `tests/hmda_data/test_ingestion*.py`에 `load_raw_data` / `Path` 기반 ingestion의 lock-before-connect·lock failure·사전 점유 프로세스 대기 실패 케이스를 먼저 추가한다.
  - **Done when:** `load_raw_data`와 `Path` 전달 `load_hmda_loans` / `load_hmda_loans_partition`이 연결 open 전 `database_mutation_lock`을 획득하고 연결 close 후 해제하며 기존 `hmda_data`·`data_operations` 테스트가 통과한다.

- [ ] `ApprovalBackfillValidator` / `execute_approved_backfill`과 파일 DB 평가 호출부의 `lock → connect → work → close → unlock` 경계를 구현한다.
  - **Covers:** `Target-state freshness` (`Backfill waits behind active process lock`, `Backfill lock failure before connect`).
  - **Test first:** `tests/reliability/test_approval_backfill_validation.py`에 `Path` 타깃의 사전 승인 검증 후 lock-before-connect, lock 획득 실패, commit 후 close/unlock/cleanup 실패 보존 및 replay 성공 회귀를 먼저 추가한다.
  - **Done when:** `execute_approved_backfill(path, request)`와 `evaluation/*`·`test_system_recovery_e2e.py` 파일 DB 경로가 lock 내부에서 연결을 열고 닫으며, `:memory:` 및 `reliability_ai` 호출자 테스트가 무회귀로 통과한다.

- [ ] 별도 프로세스(`spawn`) 간 lock-order·경합·rollback/retry 회귀 테스트를 추가해 검증한다.
  - **Covers:** `Serialized raw database mutation`, `Serialized managed Bronze mutation`, `Target-state freshness`.
  - **Test first:** 별도 프로세스가 파일 DB를 점유한 상태에서 `load_raw_data`, `run_dbt_build`, `execute_approved_backfill`, `execute_approved_schema_recovery` 조합이 현재 구현에서 `duckdb.IOException`으로 실패함을 확인하는 회귀를 작성한다.
  - **Done when:** 모든 프로세스 경합 조합(load+load, load+dbt, backfill+dbt, backfill+schema_recovery, stale-state, rollback 후 retry)이 `duckdb.IOException` 없이 통과한다.

- [ ] 관련 정본 Spec 및 OpenSpec 엄격 검증과 전체 영향 범위 품질 검사를 완료한다.
  - **Done when:** 변경된 세 capability delta가 `openspec validate --all --strict`를 통과하고 `ruff`, `ty`, `tach check`, 영향 pytest suite가 통과한다.
