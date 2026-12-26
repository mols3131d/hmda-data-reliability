# dbt Failure Boundaries

[실패 시나리오](test_dbt_failures.py)는 테스트마다 별도의 DuckDB에 정상 2025년 원천을 적재하고 현재 파일 두 개에 서로 다른 바이트를 둔다. 승격 대상은 실제 dbt가 생성한 후보이며, 오류는 파일 교체와 잠금 해제 경계에서만 주입한다.

| 시나리오                                                      | 호출 결과와 디스크 상태                                                                                               | 테스트                                                                |
| ------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| 요청하지 않은 2024년의 소득이 모두 결측                       | `QualityGateError`가 해당 연도와 결측 급증을 식별한다. 후보 JSON은 없고 현재 쌍은 그대로다.                           | `test_dirty_other_year_blocks_build_without_artifacts`                |
| 파티션 기준인 `activity_year`는 유효하고 `source_year`만 누락 | dbt가 종료 코드 1로 실패한다. 오류가 가리키는 두 파일에서 원천의 `not_null` 실패를 확인할 수 있고 현재 쌍은 그대로다. | `test_failed_dbt_source_test_leaves_diagnostics_and_previous_pair`    |
| 새 manifest가 보이는 시점에 결과 파일 교체 실패               | `DataOperationError` 뒤 이전 쌍이 복원된다. 보존된 후보를 다시 승격하면 두 파일이 모두 교체된다.                      | `test_second_replace_failure_restores_previous_pair_and_allows_retry` |
| 두 파일 교체 후 잠금 해제 실패                                | `DataOperationError`의 원인에 잠금 오류가 남는다. 현재 쌍과 후보 모두 새 바이트를 유지한다.                           | `test_unlock_failure_reports_error_after_committing_both_files`       |
