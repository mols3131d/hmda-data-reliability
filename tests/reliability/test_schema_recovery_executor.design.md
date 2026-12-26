# Table Restoration and Replay

대상 연도 프로파일은 관측 범위만 정한다. 복원 여부는 스키마와 다른 연도를 포함한 전체 파티션의 내용으로 판정한다. 실패 뒤 새 연결로 저장 상태를 대조하고, 동일 내용으로 재교체해도 사라지는 테이블 주석을 이용해 검증 재개와 교체를 구별한다.

| Scenario                                                                                                                                                    | Test                                                                                                                                |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| 승인과 후보를 대조할 수 없으면 대상 접근 전에 차단한다.                                                                                                     | `test_schema_recovery_rejects_mismatched_approval_before_candidate_access`, `test_unreadable_schema_candidate_never_reaches_target` |
| 원본이면 모든 연도를 교체하고 제3의 상태이면 보존한다.                                                                                                      | `test_schema_recovery_replaces_approved_before_state`, `test_schema_recovery_rejects_diverged_target_without_mutation`              |
| 교체·상태 검증·프로파일 실패는 롤백한다.                                                                                                                    | `test_schema_recovery_rolls_back_in_transaction_failures`, `test_schema_recovery_rolls_back_table_state_builder_failure`            |
| 실제 커밋 직전 또는 직후 같은 오류를 주입한다. 저장된 원본과 복구 완료를 구분한다. 재조회 불가 시 미확정 판정과 새 승인 안내는 정리 오류가 겹쳐도 유지된다. | `test_schema_commit_error_reports_persisted_table`                                                                                  |
| 완료 상태에서 재검증이 실패하거나 종료 중 오류가 나도 재교체하지 않는다.                                                                                    | `test_schema_replay_profile_failure_keeps_restored_state`, `test_schema_recovery_preserves_completed_state_on_cleanup_failure`      |
| 같은 잠금을 쓰는 적재기와 dbt 실행은 대상 판정과 교체 사이에 끼어들 수 없다.                                                                                | `test_schema_recovery_serializes_with_hmda_partition_writer`, `test_dbt_lock_blocks_schema_recovery_target_state_check`             |
