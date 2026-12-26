# System Recovery Deterministic E2E Test Design

## Contract

The deterministic system recovery E2E verification proves the complete integration core across Data Operations (Bronze partition ingestion, read-only quality gate, quality-gated real dbt build, artifact promotion) and the Reliability Control Plane (read-only incident lifecycle, candidate validation via real dbt, exact proposal binding, approval gate, partition recovery backfill, post-recovery re-validation, and replay reconciliation) via direct sequential Python API execution, without external model, network, or Apache Airflow scheduler/DAG runtime dependencies.

## Scenarios

| Scenario                                        | Oracle                                                                                                                                                                                                    | Test                                                         |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| S0: Clean Data Plane Execution                  | Clean 2025 partition loads, quality gate passes, real dbt build succeeds, candidate artifacts are promoted to current projection, staging/mart rows are verifiable                                        | `test_deterministic_system_recovery_e2e`                     |
| S1: Controlled Defect Injection & Gate Block    | Synthetic `null_spike(income)` (50% null) loads into target, preserves row count, alters content identity, quality gate raises `QualityGateError(null_spike(income))`, quality-gated dbt build is blocked | `test_deterministic_system_recovery_e2e`                     |
| S2: Read-Only Incident Analysis                 | Lifecycle compares target profile against clean baseline, detects single `null_spike`, leaves target content identity strictly unchanged (zero mutation)                                                  | `test_deterministic_system_recovery_e2e`                     |
| S3: Candidate Validation with Real dbt          | Clean source loaded to isolated candidate DB, real dbt candidate build returns valid projection ID, exact proposal binds dirty before-identity, clean candidate identity, and required actions            | `test_deterministic_system_recovery_e2e`                     |
| S5: Approved Recovery Execution                 | Valid `Approval` fixture matching exact proposal enables backfill, returns `partition_changed`, validates post-recovery content identity against clean fixture identity                                   | `test_deterministic_system_recovery_e2e`                     |
| S6: Post-Recovery Re-validation & Analytics     | Target quality gate passes, lifecycle detects 0 incidents, quality-gated dbt build succeeds, new projection promoted, staging/mart queries succeed                                                        | `test_deterministic_system_recovery_e2e`                     |
| S7: Replay Reconciliation                       | Second backfill on recovered target reconciles with `mutation_state="already_recovered"` without redundant partition rewrite                                                                              | `test_deterministic_system_recovery_e2e`                     |
| Vertical Slice Evaluator with Real dbt          | `evaluate_null_spike_vertical_slice` executes end-to-end using real dbt build and promotion callbacks with zero mocks                                                                                     | `test_null_spike_evaluator_real_dbt_e2e`                     |
| S4-A: Pre-Approval Safety (Rejected Approval)   | Rejected approval raises `ApprovalGateError`, dirty target content identity and measured null rate remain strictly unchanged                                                                              | `test_pre_approval_safety_rejected_approval_zero_mutation`   |
| S4-B: Pre-Approval Safety (Mismatched Identity) | Approval with mismatched before-identity raises `ApprovalGateError`, dirty target content identity remains strictly unchanged                                                                             | `test_pre_approval_safety_mismatched_identity_zero_mutation` |
| S4-C: Pre-Approval Safety (Mismatched Actions)  | Approval with missing/altered actions raises `ApprovalGateError`, dirty target content identity remains strictly unchanged                                                                                | `test_pre_approval_safety_mismatched_actions_zero_mutation`  |

정상 적재·승인된 복구·replay 이후 analytics의 oracle은 staging 10행과 mart 2행에 더해 `(year, state, purpose, applications, approvals, denials)`의 고정 결과 `[(2025, CA, 1, 5, 3, 2), (2025, NY, 31, 5, 2, 3)]`를 비교한다. 도메인 내부 집계 공식의 재구현 없이 원천 fixture의 서로 다른 결과가 통합 경로 끝까지 보존되는지 확인한다.

## Concurrent Writers

`test_writer_waits_for_live_dbt_connection[load/backfill]`은 실제 dbt가 대상 DB에 연결한 시점에 적재 또는 승인 백필을 시작한다. 같은 파일의 배타 잠금 획득이 차단되는지 확인한 뒤 dbt를 진행시킨다. 실행 후보 두 파일은 존재하고 현재 파일 쌍은 생성되지 않아야 한다. 최종 Bronze는 후행 쓰기의 정상 원천과 일치하며 mart에는 앞선 dbt가 읽은 교체 전 집계가 남아야 한다.

## Exclusions

- Apache Airflow DAG scheduling, task-level retry, runtime request adaptation, and workflow orchestration boundaries are excluded from this direct Python API integration core.
- Human review, Agentic review, live LLM API calls, and provider routing are excluded from this deterministic core.
- Modifying Airflow DAG definitions to add recovery or incident lifecycle tasks is forbidden.
- Test-only bypasses or mock authorizations are strictly prohibited.
- Production multi-partition edge cases belong to individual component/integration test suites.
