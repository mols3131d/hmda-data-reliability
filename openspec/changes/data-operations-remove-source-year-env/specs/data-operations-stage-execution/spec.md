# data-operations-stage-execution Delta

## MODIFIED Requirements

### Requirement: Independent stage execution

시스템은 raw load와 dbt build를 서로 독립적으로 호출할 수 있는 stage로 제공해야 한다(SHALL). 각 stage는 전체 pipeline 순서를 자체적으로 조율해서는 안 된다(MUST NOT). 시스템은 environment override(`HMDA_RELIABILITY_DUCKDB_PATH`, `HMDA_RELIABILITY_SOURCE_ROOT`)를 해석한 공통 request를 제공해야 한다(SHALL).

#### Scenario: Ignore source year environment variable

- **GIVEN** `HMDA_RELIABILITY_SOURCE_YEAR`가 설정되어 있을 때
- **WHEN** caller가 환경 기반 Data Operations request를 생성할 때
- **THEN** 시스템은 해당 환경변수를 무시하고 `DataOperationRequest.source_year` 기본값을 유지해야 한다.

## REMOVED Requirements

- `HMDA_RELIABILITY_SOURCE_YEAR` 환경변수에 대한 validation error 시나리오 (`Invalid source year setting`)를 제거한다.
