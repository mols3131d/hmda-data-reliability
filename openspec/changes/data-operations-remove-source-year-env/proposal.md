# Change: `HMDA_RELIABILITY_SOURCE_YEAR` 환경변수 바인딩 제거

## Why

`source_year`는 환경 설정이 아니라 실행 시점의 파티션 인자(explicit `DataOperationRequest` 또는 Airflow `Param`)다. `HMDA_RELIABILITY_SOURCE_YEAR` 환경변수 바인딩을 제거해 설정 경계를 단순화한다.

## What Changes

- `data_operation_request_from_environment` 및 `data_operation_request_from_runtime`에서 `HMDA_RELIABILITY_SOURCE_YEAR` 환경변수 읽기를 제거한다.
- `DataOperationRequest.source_year` 기본값(`2025`), 명시적 입력, Airflow `Param`은 그대로 유지한다.
- `.env.example`에서 `HMDA_RELIABILITY_SOURCE_YEAR`를 제거한다.
