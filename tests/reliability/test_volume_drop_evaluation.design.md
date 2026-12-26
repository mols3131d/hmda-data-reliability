# Volume Drop Evaluation Test Design

## Database Isolation

- `test_volume_drop_rejects_working_database_alias_before_writes`는 기준·후보 DB 각각에 대해 같은 경로, 생성 전 심볼릭 링크, 이미 있는 하드 링크를 검사한다. 거부 뒤 경로의 생성 여부와 기존 파일의 바이트를 비교한다.
- `test_volume_drop_rejects_duckdb_path_aliases`는 임시 홈과 작업 디렉터리를 분리하고 DuckDB가 두 경로에서 같은 표를 읽는지 먼저 확인한다. 대상·작업 공간의 `~` 확장과 대상의 `file:/` 접두어를 다룬다.
- `test_volume_drop_distinguishes_literal_tilde_from_home`은 절대경로 중간의 `~`가 실제 디렉터리 이름이면 홈 아래 파일과 구별해 평가가 성공하는지 확인한다.
- `test_volume_drop_reuses_target_and_workspace_databases`는 같은 대상과 작업 공간에 두 번 실행해 복구 결과와 재실행 상태를 비교한다.

## Verification After Replay

복구와 재실행은 임시 DuckDB에서 수행한다. `_assert_committed_recovery`는 두 실행의 내용 식별자와 별도 읽기 전용 연결에서 관측한 실제 파티션을 원본 기준과 대조한다. 검증 실패 시 첫 변경을 보존하고 검증 재개가 필요한지 확인한다.

- `test_volume_drop_preserves_recovery_on_lifecycle_failure`는 생애주기 오류가 발생하면 대상 검증을 중단하고 실패 유형·원인과 현재 산출물을 남기는지 확인한다.
- `test_volume_drop_preserves_recovery_on_read_only_connection_failure`는 승인 시점부터 쓰기 연결을 유지해 생애주기의 읽기 전용 연결이 거부되도록 한다. 연결을 닫은 뒤 실제 파티션을 다시 읽는다.
- `test_volume_drop_preserves_target_and_observation_failures`는 대상 검증과 산출물 재조회가 모두 실패하면 원래 오류와 읽지 못한 산출물 경로를 남기고 투영 목록을 비우는지 검사한다.
- `test_volume_drop_vertical_slice_records_target_dbt_failure`는 dbt 실행 실패 경로, 오류 컨텍스트와 읽기 잠금 아래 확인한 산출물을 대조한다.
- `test_post_promotion_data_operation_failure_reports_actual_current_projection`은 승격 직후 관측에 실패해도 실제 승격된 산출물 식별자를 확인한다.
- `test_volume_drop_propagates_runtime_error_after_promotion`은 예상하지 못한 실행 오류가 호출자에게 전파되는지 확인한다.
