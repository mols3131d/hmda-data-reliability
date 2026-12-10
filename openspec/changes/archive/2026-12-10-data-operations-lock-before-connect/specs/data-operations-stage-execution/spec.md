---
type: openspec-spec-driven-tdd-spec
category: spec
title: data-operations-stage-execution
description: raw load 스테이지가 파일 기반 DuckDB 연결을 열기 전에 공통 database mutation lock을 획득·유지하도록 계약을 추가한다.
tags:
  - "capability:data-operations-stage-execution"
---

## ADDED Requirements

### Requirement: Serialized raw database mutation

시스템은 file-based target DuckDB에서 raw load를 실행할 때 target DuckDB 연결을 열기 전에 공통 database mutation lock을 획득하고 연결이 닫힌 뒤에 lock을 해제해야 한다(SHALL). Lock을 획득할 수 없으면 DuckDB 연결을 열지 않고 caller가 식별할 수 있는 domain failure로 종료해야 한다(SHALL).

#### Scenario: Raw load waits behind active writer

- **GIVEN** 같은 파일 DuckDB를 사용하는 dbt build 등 선행 작업이 공통 mutation lock과 열린 연결을 보유하고 있을 때
- **WHEN** `load_raw_data`를 호출할 때
- **THEN** 후행 `load_raw_data`는 선행 프로세스가 연결을 닫고 lock을 해제할 때까지 기다린 뒤 `duckdb.IOException` 없이 적재를 완료해야 한다.

#### Scenario: Raw load mutation lock failure

- **WHEN** `load_raw_data`가 target DuckDB mutation lock을 준비하거나 획득할 수 없을 때
- **THEN** target DuckDB 연결을 열거나 table을 변경하지 않고 domain failure로 종료해야 한다.
