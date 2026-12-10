---
type: openspec-spec-driven-tdd-spec
category: spec
title: hmda-data-ingestion
description: database path 대상 HMDA full-load와 partition replacement가 DuckDB 연결 수명을 공통 mutation lock 내부에서 소유하도록 계약을 확장한다.
tags:
  - "capability:hmda-data-ingestion"
---

## MODIFIED Requirements

### Requirement: Serialized managed Bronze mutation

시스템은 file-based DuckDB target에 대한 HMDA full-load와 partition replacement를 공통 database mutation lock 안에서 실행하고, full-load 종료 또는 partition transaction의 commit/rollback까지 lock을 유지해야 한다(SHALL). Database path 대상 호출에서는 lock 획득 뒤에 target 연결을 열고 연결 종료 후 lock을 해제해야 한다(SHALL). 이미 열린 파일 연결을 전달하는 caller가 전체 연결 수명의 serialization을 책임진다. Expected identity가 있는 partition replacement는 lock 안에서 actual identity를 재계산해야 하며(SHALL), 기존 full-load의 validation-after-replacement failure semantics를 유지해야 한다(SHALL).

#### Scenario: Concurrent full-load writers

- **GIVEN** 두 full-load request가 같은 physical DuckDB file을 대상으로 할 때
- **WHEN** 첫 request가 target replacement를 실행 중일 때
- **THEN** 두 번째 request는 첫 full-load call이 성공 또는 실패로 종료되고 mutation lock이 해제될 때까지 target mutation을 시작해서는 안 된다.
- **AND** 두 번째 request가 database path를 받으면 mutation lock을 획득한 뒤 target 연결을 열어야 한다.

#### Scenario: Concurrent expected-state partition replacement

- **GIVEN** 두 partition replacement가 같은 approved before identity를 사용하고 첫 request가 target을 변경했을 때
- **WHEN** 두 번째 request가 mutation lock을 획득할 때
- **THEN** 두 번째 request는 current identity를 다시 계산하고 stale-state failure로 target mutation 없이 종료해야 한다.

#### Scenario: Concurrent unrelated partition writer

- **GIVEN** 두 managed writer가 같은 database의 서로 다른 partition을 변경하려 할 때
- **WHEN** 한 writer가 mutation lock을 보유할 때
- **THEN** 다른 writer는 선행 writer의 database-level lock이 해제된 뒤에 mutation을 진행해야 한다.

#### Scenario: Mutation lock failure

- **WHEN** HMDA ingestion이 target database mutation lock을 획득하지 못할 때
- **THEN** table·partition을 변경하지 않고 domain failure로 종료해야 한다.
- **AND** database path 대상 호출에서는 target DuckDB 연결을 열기 전에 실패해야 한다.
