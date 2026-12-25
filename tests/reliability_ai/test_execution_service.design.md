# Delegated Investigation and Recovery

[위임 실행 계약](../../openspec/specs/reliability-agentic-review/spec.md#requirement-delegated-task-limits-and-recovery-reporting)에 따라 조사 실패가 복구를 막는 시점과 별도 승인으로 복구가 가능한 시점을 구분한다.

- `test_provider_failure_is_not_reported_as_completed`는 제공자 연결 실패 시 복구 함수를 호출하지 않고 조사 실패 원인을 남기는지 확인한다.
- `test_failed_investigation_leaves_backfill_to_an_independent_approval`는 복구 후보와 같은 스키마의 임시 DuckDB에 소득 결측 한 건을 만든다. 유효한 승인을 주고 고정 시계와 대역 전송으로 잘못된 보고서를 한 번 반환한다. 원문을 보존하고 실행 영수증이 없으며, DB를 다시 열었을 때 전체 행과 파티션 식별자가 같고 승인도 그대로여야 한다. 같은 제안에 별도 승인 ID를 부여해 `execute_approved_backfill`을 직접 호출한다. 반환된 `BackfillValidationResult`의 승인 ID와 조치, 재검증 결과를 실제 행의 소득 120과 결측률 0으로 대조한다.
- `test_delegated_task_reports_real_backfill_and_domain_approval_block`는 조사 성공 후 승인 대기, 승인 완료, 연결 오류별로 대상 상태와 위임 보고의 `ExecutionReceipt`를 확인한다. 독립 복구 결과를 실패한 위임의 영수증으로 사용하지 않는다.
