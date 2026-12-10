---
type: openspec-spec-driven-tdd-spec
category: spec
title: reliability-recovery-backfill
description: database path 대상 partition backfill이 사전 승인 검증 이후 공통 mutation lock 내부에서 DuckDB 연결을 열고 닫도록 계약을 보강한다.
tags:
  - "capability:reliability-recovery-backfill"
---

## MODIFIED Requirements

### Requirement: Target-state freshness

시스템은 candidate validation 당시 target state를 approval에 결합하고 첫 target mutation 직전에 같은 state인지 다시 확인해야 한다(SHALL). Target-state 확인과 첫 mutation 사이에는 local concurrent writer가 끼어들 수 없는 serialization 경계를 제공해야 한다(SHALL). Database path 대상 backfill에서는 approval 및 scope 검증 뒤 mutation lock을 획득한 다음 target DuckDB 연결을 열고, 작업 완료 후 연결을 닫은 뒤 lock을 해제해야 한다(SHALL). 이미 열린 파일 연결을 전달하는 caller가 전체 연결 수명의 serialization을 책임진다.

#### Scenario: Stale target

- **GIVEN** approval 이후 target partition content가 변경되었을 때
- **WHEN** approved recovery가 실행될 때
- **THEN** 첫 target mutation 전에 중단하고 새 candidate validation과 approval을 요구해야 한다.

#### Scenario: Backfill waits behind active process lock

- **GIVEN** 같은 파일 DuckDB를 사용하는 dbt build 등 선행 작업이 공통 mutation lock과 열린 연결을 보유하고 있을 때
- **WHEN** database path 대상으로 approved backfill을 실행할 때
- **THEN** backfill은 선행 프로세스가 연결을 닫고 lock을 해제할 때까지 대기한 뒤 `duckdb.IOException` 없이 target state를 확인해야 한다.

#### Scenario: Backfill lock failure before connect

- **WHEN** database path 대상 approved backfill이 mutation lock을 획득하지 못할 때
- **THEN** target DuckDB 연결을 열거나 partition을 변경하지 않고 `mutation_state=None`인 `BackfillValidationError`로 종료해야 한다.

#### Scenario: Target connection cleanup fails after completed work

- **GIVEN** database path 대상 backfill 또는 replay가 완료되었을 때
- **WHEN** target 연결 종료 또는 mutation lock 해제에 실패할 때
- **THEN** `BackfillValidationError`에 완료된 mutation state와 `resume_verification` 근거를 보존해야 한다.
