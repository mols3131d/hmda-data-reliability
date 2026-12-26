# Delegated Investigation and Recovery

[위임 실행 계약](../../openspec/specs/reliability-agentic-review/spec.md#requirement-delegated-task-limits-and-recovery-reporting)에 따라 조사 전 대상 대조, 조사 후 승인 검증과 실제 변경 결과를 구분한다.

## Target and Authority

`detected_backfill`은 표준 `DataOperationRequest`의 논리 자산과 물리 테이블을 그대로 쓴다. 임시 DuckDB에서 소득 120인 한 행의 기준 프로필을 측정한 뒤 소득을 NULL로 바꾸고 다시 측정한다. 실제 탐지와 초안 생성을 거쳐 조사 입력을 만들고 깨끗한 후보의 내용 식별자에 별도로 승인을 연결한다. 전송은 대역으로 격리한다.

- `test_delegated_backfill_recovers_detected_null_spike`는 표준 열 목록과 전체 열을 뜻하는 빈 목록에서 영수증의 승인·제안 ID와 복구 결과를 확인한다. 재측정한 소득 결측률은 0이고 DB를 다시 열면 소득이 120이며 파티션이 승인된 후보와 같아야 한다.
- `test_delegated_task_rejects_conflicting_inputs_before_investigation`은 사건·대상·파일·스냅샷 참조 충돌과 동시 요청을 각각 검증한다. `test_misbound_profile_blocks_investigation_without_changing_target`은 자산·테이블·연도가 다르거나 대출액만 측정해 소득 결측률이 누락될 경우 전송이 없고 소득과 내용 식별자가 그대로인지 확인한다.
- `test_null_spike_blocks_approved_schema_recovery_before_investigation`은 두 이름이 같은 기존 입력에 실제 스키마 복구 승인과 실행 권한을 준다. 조사를 시작하지 않고 대상 전체의 스키마와 내용 식별자가 유지되어야 한다.
- `test_standard_draft_completes_without_recovery_authority`는 표준 초안을 그대로 사용한다. `test_delegated_task_unapproved_remediation_generates_action_proposal`은 별도로 승인 대기 백필을 명시한 초안만 제안을 반환하는지 확인한다. `test_rejected_backfill_cannot_be_authorized_by_task`는 작업의 승인 요구를 꺼도 외부 거부가 유효한지 확인한다. 세 경우 모두 실행 영수증이 없고 원래 결측과 파티션 식별자가 유지되어야 한다.

## Investigation and Recovery

- `test_provider_failure_is_not_reported_as_completed`는 제공자 연결 실패 시 복구 함수를 호출하지 않고 조사 실패 원인을 남기는지 확인한다.
- `test_failed_investigation_leaves_backfill_to_an_independent_approval`는 복구 후보와 같은 스키마의 임시 DuckDB에 소득 결측 한 건을 만든다. 유효한 승인을 주고 고정 시계와 대역 전송으로 잘못된 보고서를 한 번 반환한다. 원문을 보존하고 실행 영수증이 없으며, DB를 다시 열었을 때 전체 행과 파티션 식별자가 같고 승인도 그대로여야 한다. 같은 제안에 별도 승인 ID를 부여해 `execute_approved_backfill`을 직접 호출한다. 반환된 `BackfillValidationResult`의 승인 ID와 조치, 재검증 결과를 실제 행의 소득 120과 결측률 0으로 대조한다.
- `test_delegated_task_reports_real_backfill_and_domain_approval_block`는 조사 성공 후 승인 대기, 승인 완료, 연결 오류별로 대상 상태와 위임 보고의 `ExecutionReceipt`를 확인한다. 독립 복구 결과를 실패한 위임의 영수증으로 사용하지 않는다.
