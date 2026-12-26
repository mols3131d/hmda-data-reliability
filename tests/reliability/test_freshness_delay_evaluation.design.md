# Freshness Delay Evaluation Test Design

## Contract

The evaluator owns an isolated Bronze-ingestion clock experiment. It must keep
logical HMDA content and schema stable while changing only scoped `ingested_at`,
require exact external approval, recover through the compound content/temporal
gate, and replay without another overwrite.

## Scenarios

| Scenario                            | Oracle                                                                                                                                                       | Test                                                                                                                                                  |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Controlled delay and recovery       | Exact fixed timestamps, one `freshness_delay`, equal identities, successful recovery and replay                                                              | `test_freshness_delay_vertical_slice_recovers_and_replays`                                                                                            |
| Existing or aliased database path   | Reject before workspace creation or callback                                                                                                                 | `test_freshness_evaluation_rejects_existing_database_before_side_effects`, `test_freshness_evaluation_rejects_aliased_database_paths`                 |
| Invalid delay boundary              | Reject `delay_minutes < max_age_minutes` before side effects                                                                                                 | `test_freshness_evaluation_rejects_insufficient_delay`                                                                                                |
| Inexact controlled timestamp        | Reject before validation or approval callbacks                                                                                                               | `test_freshness_evaluation_rejects_inexact_controlled_timestamp`                                                                                      |
| Candidate changes during validation | Re-measure exported artifact and reject before proposal or approval                                                                                          | `test_freshness_evaluation_rejects_validation_mutation_before_approval`                                                                               |
| Temporal target drift               | No recovery mutation; request new validation and approval                                                                                                    | `test_freshness_evaluation_reports_temporal_target_drift`                                                                                             |
| 교체 커밋 응답 유실                 | 이후 시각은 복원돼도 잠금 안에서 재조회하지 못하면 변경 여부는 미확정으로 남기고 새 승인을 요청한다. 재조회에 성공하면 변경을 확인하고 검증 재개를 보고한다. | `test_freshness_delay_reports_lost_commit_response`                                                                                                   |
| Expired replay                      | Preserve completed recovery and require new validation and approval                                                                                          | `test_freshness_evaluation_classifies_expired_replay_for_new_approval`                                                                                |
| Invalid recovery or replay result   | Stop before target validation and preserve the failed oracle                                                                                                 | `test_freshness_evaluation_rejects_failed_recovery_validation`                                                                                        |
| Unresolved post-recovery incident   | Stop before target validation with detected incident evidence                                                                                                | `test_freshness_evaluation_blocks_target_validation_for_unresolved_incident`                                                                          |
| Failure after freshness acceptance  | Preserve recovery/replay observations and resume verification                                                                                                | `test_freshness_evaluation_preserves_evidence_on_target_validation_failure`, `test_freshness_evaluation_preserves_evidence_on_post_lifecycle_failure` |
| Unavailable candidate measurement   | Reject before candidate validation or approval                                                                                                               | `test_freshness_evaluation_rejects_unavailable_candidate_before_approval`                                                                             |

## Approval Error Wording

`test_freshness_evaluation_reports_temporal_target_drift`와 `test_freshness_evaluation_classifies_expired_replay_for_new_approval`은 실제 거부 사유를 유지한 채 예외 문구만 바꿔 실행한다. 승인 전후 어느 시각에도 해당하지 않는 대상은 `diverged_target`이다. 재실행에서 후보가 먼저 만료되면 `replay_failure`에 첫 복구의 변경 사실을 남긴다. 두 경우 모두 새 검증과 승인이 필요하다.

## Exclusions

- Source publication freshness, downloading, scheduling, alerting, and production
  database mutation are outside this evaluator.
- Exact transaction race coverage belongs to partition-loader and recovery-executor
  component tests.
