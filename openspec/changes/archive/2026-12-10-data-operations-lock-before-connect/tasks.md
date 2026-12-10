---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Serialize DuckDB Connections Inside Mutation Lock
description: raw load, HMDA ingestion, partition backfill의 lock-before-connect 경계와 별도 프로세스 동시성·복구 회귀 검증을 구현한다.
tasks_completed: 4
tasks_total: 4
---

## Tasks

- [x] `hmda_data.ingestion`과 `data_operations.runner.load_raw_data`의 `lock → connect → work → close → unlock` 경계를 구현한다.
  - **Covers:** `Serialized raw database mutation`, `Serialized managed Bronze mutation`.
  - **Done when:** `load_raw_data`와 `Path` 전달 `load_hmda_loans` / `load_hmda_loans_partition`이 연결 open 전 `database_mutation_lock`을 획득하고 연결 close 후 해제하며 기존 `hmda_data`·`data_operations` 테스트가 통과한다.

- [x] `ApprovalBackfillValidator` / `execute_approved_backfill`과 partition 평가 호출부의 `lock → connect → work → close → unlock` 경계를 구현한다.
  - **Covers:** `Target-state freshness` (`Backfill waits behind active process lock`, `Backfill lock failure before connect`).
  - **Done when:** 파일 경로 복구가 승인 검증 후 lock 안에서 연결을 열고 닫으며, close/unlock 오류가 완료 상태를 보존하고 같은 승인으로 replay할 수 있다. `null_spike`, `volume_drop`, `freshness_delay` 평가와 `:memory:` 및 `reliability_ai` 호출자 테스트가 통과한다.

- [x] 별도 프로세스에서 실제 dbt와 적재·승인된 backfill의 경합을 검증한다.
  - **Covers:** `Serialized raw database mutation`, `Serialized dbt database mutation`, `Target-state freshness`.
  - **Done when:** `test_writer_waits_for_live_dbt_connection`의 두 사례에서 실제 `dbt build`가 열린 연결을 유지하는 동안 후행 적재 또는 backfill이 공통 lock 경합을 관찰하고, 각 작업이 성공하며 dbt mart와 최종 Bronze가 실행 순서에 맞는 내용을 보존한다.
  - **Evidence:** 별도의 합성 lock holder는 DB 점유에 대한 대기를 확인한다. 기존 stale-state·schema recovery 테스트와 파일 DB의 INSERT 실패 후 rollback·retry 테스트는 해당 계약을 별도로 확인한다.

- [x] 관련 정본 Spec 및 OpenSpec 엄격 검증과 전체 영향 범위 품질 검사를 완료한다.
  - **Done when:** 세 capability의 정본 Spec에 검증된 계약을 반영하고 `openspec validate --all --strict`, `ruff`, `ty`, `tach check`, 영향 pytest suite가 통과한다.
