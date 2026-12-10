# data-operations-stage-execution Specification

## Purpose

HMDA raw load와 dbt build를 orchestration과 분리된 application stage로 실행하고 caller가 처리할 수 있는 결과와 실패 경계를 제공하는 계약을 정의한다.

## Requirements

### Requirement: Independent stage execution

시스템은 raw load와 dbt build를 서로 독립적으로 호출할 수 있는 stage로 제공해야 한다(SHALL). 각 stage는 전체 pipeline 순서를 자체적으로 조율해서는 안 된다(MUST NOT). 시스템은 environment override(`HMDA_RELIABILITY_DUCKDB_PATH`, `HMDA_RELIABILITY_SOURCE_ROOT`)를 해석한 공통 request를 제공해야 한다(SHALL).

시스템은 `source_year`를 명시적 `DataOperationRequest` 입력 또는 Airflow DAG `source_year` 실행 인자로 받아야 한다(SHALL). 연도를 생략하면 `DataOperationRequest`의 기본값 `2025`를 사용해야 한다(SHALL).

#### Scenario: Direct stage call

- **WHEN** caller가 유효한 request로 하나의 stage를 호출할 때
- **THEN** 해당 stage의 결과만 반환되어야 한다.

#### Scenario: Stage isolation

- **WHEN** caller가 raw load 또는 dbt build stage 하나만 직접 호출할 때
- **THEN** 다른 pipeline stage가 암묵적으로 실행되어서는 안 된다.

#### Scenario: Environment-backed execution request

- **GIVEN** `HMDA_RELIABILITY_DUCKDB_PATH` 또는 `HMDA_RELIABILITY_SOURCE_ROOT`가 설정되어 있을 때
- **WHEN** caller가 환경 기반 Data Operations request를 생성할 때
- **THEN** request는 설정된 값을 database path와 source root에 사용해야 한다.

#### Scenario: Absent environment settings

- **GIVEN** 지원되는 pipeline environment key가 설정되지 않았을 때
- **WHEN** caller가 환경 기반 Data Operations request를 생성할 때
- **THEN** request는 HMDA Data Reliability local default를 사용해야 한다.

#### Scenario: Invalid source year setting

- **GIVEN** 명시적 `source_year`를 정수로 해석할 수 없거나 값이 `2000`~`2100` 범위를 벗어날 때
- **WHEN** caller가 Data Operations request를 생성할 때
- **THEN** 시스템은 `source_year`를 식별하는 validation error를 발생시켜야 한다.

#### Scenario: Ignore source year environment variable

- **GIVEN** `HMDA_RELIABILITY_SOURCE_YEAR`에 임의의 값이 설정되어 있을 때
- **WHEN** caller가 명시적 연도 없이 Data Operations request를 생성할 때
- **THEN** 시스템은 해당 환경변수를 무시하고 `DataOperationRequest.source_year` 기본값을 유지해야 한다.

#### Scenario: Explicit source year

- **WHEN** caller가 유효한 `source_year`를 request 또는 Airflow DAG 실행 인자로 전달할 때
- **THEN** request는 명시된 연도를 사용해야 한다.

### Requirement: Raw load delegation

Raw load stage는 HMDA source discovery와 ingestion behavior를 `hmda-data` domain에 위임하고 처리 파일 수와 적재 행 수를 결과로 제공해야 한다(SHALL).

#### Scenario: Successful raw load

- **WHEN** 유효한 HMDA load request를 실행할 때
- **THEN** stage는 configured target에 대한 ingestion을 호출하고 처리 범위와 row count를 반환해야 한다.

### Requirement: dbt build execution

시스템은 request의 dbt project와 profile 설정으로 build를 실행하고 성공한 현재 실행의 `manifest.json`과 `run_results.json`을 확인한 뒤에만 성공 결과를 반환해야 한다(SHALL).

#### Scenario: Successful dbt build

- **WHEN** dbt process가 정상 종료되고 현재 실행 artifact가 존재할 때
- **THEN** stage는 성공 상태와 두 artifact 위치를 반환해야 한다.

#### Scenario: Stale artifacts are not current success

- **WHEN** 이전 실행 artifact가 존재하지만 현재 dbt 실행이 새 필수 artifact를 제공하지 못할 때
- **THEN** stage는 이전 artifact만으로 현재 실행을 성공으로 보고해서는 안 된다.

### Requirement: dbt failure boundary

시스템은 process 시작 실패, timeout, non-zero exit 또는 필수 artifact 누락을 성공으로 보고해서는 안 된다(MUST NOT). 실패는 caller가 처리할 수 있는 data-operations domain error로 노출해야 한다(SHALL).

#### Scenario: Process or artifact failure

- **WHEN** dbt process가 실패하거나 필수 artifact를 제공하지 못할 때
- **THEN** stage는 실패 원인을 식별할 수 있는 domain failure로 종료해야 한다.

### Requirement: Serialized dbt database mutation

시스템은 file-based target DuckDB에서 dbt build subprocess를 시작하기 전에 공통 database mutation lock을 획득하고 subprocess 종료까지 유지해야 한다(SHALL). Lock을 획득할 수 없으면 dbt process를 시작해서는 안 되며(MUST NOT), caller가 식별할 수 있는 Data Operations failure로 종료해야 한다(SHALL).

#### Scenario: Recovery holds database mutation lock

- **GIVEN** approved recovery가 target DuckDB mutation lock을 보유할 때
- **WHEN** 같은 target에 dbt build stage를 요청할 때
- **THEN** dbt process는 recovery가 commit 또는 rollback하고 lock을 해제한 뒤에만 시작할 수 있어야 한다.

#### Scenario: dbt build holds database mutation lock

- **GIVEN** dbt build subprocess가 target DuckDB mutation lock 안에서 실행 중일 때
- **WHEN** HMDA ingestion 또는 recovery가 같은 target을 변경하려 할 때
- **THEN** 해당 mutation은 dbt process 종료와 lock release 뒤에 target state를 확인해야 한다.

#### Scenario: dbt mutation lock failure

- **WHEN** target DuckDB mutation lock을 준비하거나 획득할 수 없을 때
- **THEN** dbt process 시작 전에 Data Operations failure로 종료해야 한다.

### Requirement: Serialized raw database mutation

시스템은 file-based target DuckDB에서 raw load를 실행할 때 target DuckDB 연결을 열기 전에 공통 database mutation lock을 획득하고 연결이 닫힌 뒤에 lock을 해제해야 한다(SHALL). Lock을 획득할 수 없으면 DuckDB 연결을 열지 않고 caller가 식별할 수 있는 domain failure로 종료해야 한다(SHALL).

#### Scenario: Raw load waits behind active writer

- **GIVEN** 같은 파일 DuckDB를 사용하는 dbt build 등 선행 작업이 공통 mutation lock과 열린 연결을 보유하고 있을 때
- **WHEN** `load_raw_data`를 호출할 때
- **THEN** 후행 `load_raw_data`는 선행 프로세스가 연결을 닫고 lock을 해제할 때까지 기다린 뒤 `duckdb.IOException` 없이 적재를 완료해야 한다.

#### Scenario: Raw load mutation lock failure

- **WHEN** `load_raw_data`가 target DuckDB mutation lock을 준비하거나 획득할 수 없을 때
- **THEN** target DuckDB 연결을 열거나 table을 변경하지 않고 domain failure로 종료해야 한다.
