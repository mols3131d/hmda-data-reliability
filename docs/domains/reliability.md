---
title: "Reliability: Evidence, Approval And Recovery"
description: "Deterministic evidence 기반 incident 판단, read-only lifecycle, approval-bound recovery와 replay/evaluation 경계를 설명합니다."
categories:
  - reliability
tags:
  - data-quality
  - data-profiling
  - deterministic-validation
  - evaluation
  - evidence-first
  - incident
  - recovery
  - replay
  - rollback
---

# Reliability: Evidence, Approval And Recovery

**`reliability`는 deterministic evidence로 incident를 판단하고, read-only analysis와 승인된 state mutation을 분리한다.** Lifecycle은 profile, detection, impact와 `RemediationDraft`를 만들고, recovery와 evaluation은 별도 API에서 명시적으로 실행한다.

> [!IMPORTANT]
> **Lifecycle은 데이터를 변경하지 않는다.** `RemediationDraft`는 실행 지시나 approval이 아니며, recovery authority는 scope에 맞는 exact validated recovery proposal과 corresponding external approval에서만 나온다.

## Scope

| In scope                                                                 | Out of scope                                                  |
| ------------------------------------------------------------------------ | ------------------------------------------------------------- |
| metadata/profile evidence, incident detection과 read-only quality policy | source acquisition과 dbt model 작성                           |
| dbt lineage impact와 deterministic remediation draft                     | Airflow data-plane orchestration                              |
| validated recovery proposal과 approved recovery                          | AI review와 provider runtime                                  |
| deterministic recovery/replay evaluation                                 | automatic approval, human approval UI와 production monitoring |

Normative behavior는 [`../../openspec/specs/`](../../openspec/specs/)의 Reliability capability Specs가 소유한다. Bounded 조사·외부 승인 요청의 위임 조합은 [Reliability AI](review-ai.md), provider invocation mechanics는 [Runtime AI](runtime-ai.md)가 소유한다.

## Read-Only Lifecycle

```mermaid
flowchart TB
    raw[("Bronze State")]
    baseline["Baseline Profile"]
    artifacts["Current dbt Artifact Pair"]

    subgraph lifecycle ["Read-Only Lifecycle"]
        evidence["Metadata Evidence + Current Profile"] --> detection["Deterministic Detection"]
        detection -->|0..n| incident["Incident + Evidence"] --> impact["Impact Analysis"]
        impact -.->|advisory only| draft["RemediationDraft"]
    end

    raw -.->|read-only evidence| evidence
    baseline -->|comparison reference| detection
    artifacts -.->|lineage / run evidence| impact
```

Detection은 volume, null, schema와 freshness 같은 deterministic rule을 다룬다. Freshness는 Bronze에서 실제로 측정 가능한 timestamp를 사용하며 측정 불가능한 상태를 fresh로 간주하지 않는다. Exact threshold와 evidence payload는 canonical Spec을 따른다.

`evaluate_profile_quality_gate()`는 current profile에 MVP quality policy를 적용해 blocking 이상을 `QualityGateError`로 표현한다. Data Operations가 profile I/O를 조합하고 Airflow는 이 domain failure를 task state로 번역하므로 Reliability는 orchestration runtime에 의존하지 않는다.

## Recovery Path

```mermaid
flowchart TB
    incident["Incident + Evidence"] -->|bind incident + target| proposal["Validated Recovery Proposal"]
    candidate["Validated Recovery Candidate"] -->|bind candidate + before / after state| proposal
    proposal -->|exact proposal| approval["External Approval"]
    approval -->|same approved proposal| recheck{"Approved candidate still valid?"}

    recheck -->|no| stop(["Stop · new validation + approval required"])
    recheck -->|yes| gate{"Current Target State"}

    gate -->|approved before-state| recovery["Apply Approved Mutation"]
    gate -->|expected after-state| verify["Re-validation"]
    gate -->|other / expired| stop

    recovery --> verify
    verify -->|passed| done(["Validated"])
    verify -.->|retry / replay needed| replay["Replay / Reconciliation"]
    replay -->|re-check same approval| recheck
```

[읽기 전용 사고 분석](../../src/hmda_reliability/data_operations/incident_lifecycle.py)은 탐지·영향 분석·조치 초안에서 끝난다. 초안이나 AI 제안에는 쓰기 권한이 없다. 실행부는 외부 승인이 사고, 제안, 대상, 후보, 검증 근거와 필수 작업에 결합됐는지 확인하고 임시 Parquet의 내용을 대조한다. 재호출할 때도 이 검사를 반복한다.

### Commit Boundaries

- [백필](../../src/hmda_reliability/reliability/remediation/recovery/executor.py)의 `execute_approved_backfill`은 `Approval`과 `RecoveryProposal`을 확인한다. 파일 경로를 받으면 대상 잠금 안에서 연결을 열고 후보를 준비한다. [적재기](../../src/hmda_reliability/hmda_data/ingestion/partition.py)가 트랜잭션 안에서 승인된 원본을 다시 확인하고 연도 또는 파일을 교체한다. **커밋 뒤** 연도 전체의 프로파일과 대상 내용 식별자를 검증한다. 지연 복구는 내용이 같아도 적재 시각을 대조하며 내용 검증과 시간 검증 결과를 따로 남긴다.
- [스키마 복원](../../src/hmda_reliability/reliability/remediation/recovery/schema_executor.py)의 `execute_approved_schema_recovery`는 `SchemaRecoveryApproval`과 `SchemaRecoveryProposal`을 확인한다. 후보 DB의 잠금을 풀고 대상 잠금을 얻은 뒤 스키마와 모든 파티션을 대조한다. 테이블 전체를 교체하고 **커밋 전** 전체 상태와 관측 연도의 프로파일을 검증한다. 검증 실패로 롤백하면 원본이 남고 같은 승인으로 다시 시도할 수 있다.

두 방식 모두 파일 연결을 닫은 뒤 대상 잠금을 푼다. 백필에 이미 열린 연결을 넘기면 호출자가 연결 수명 전체에 걸쳐 잠금을 유지한다.

두 복구 요청에서 프로파일의 `partition_column`에 지정한 `activity_year`는 `source_year`의 별칭이다. 예를 들어 2025년 원천에 활동 연도가 2024인 행이 있으면 2025년 프로파일에 포함한다. 원천의 두 값은 그대로 둔다. [파일 지정 백필](../../tests/reliability/test_backfill_profile_scope.py)은 교체할 파일만 제한하며 [테이블 복원](../../tests/reliability/test_schema_recovery_executor.py)은 관측 연도 밖의 행도 검증하고 복원한다.

### Failure and Retry

승인 게이트가 실행을 차단하면 [`ApprovalGateError.reason`](../../src/hmda_reliability/reliability/errors.py)으로 사유를 확인한다. 백필에서 대상이 승인된 원본과 복구 결과 어디에도 해당하지 않으면 내용과 지연 복구 모두 `diverged_target`이다. 원본을 확인한 뒤 교체 트랜잭션 안에서 변경을 발견하면 `stale_target`이다. 두 경우 모두 쓰기를 차단한다.

실패하면 이번 호출이 수행한 작업과 현재 저장된 상태를 구별한다. 적재 또는 커밋 결과가 불분명하면 대상 잠금 안에서 별도 연결로 저장된 상태를 읽는다. 프로파일·정리·잠금 해제 실패는 앞서 완료한 작업을 취소하지 않는다. 종료 중 오류에 포함된 상태는 잠금 안에서 마지막으로 확인한 값이다.

| 다시 확인한 대상 | 다음 호출의 판단                                                                                                        |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------- |
| 복구 완료        | `already_recovered` 또는 `already_restored`로 교체를 생략하고 검증만 재개한다. 지연 복구는 허용 시간이 지나면 중단한다. |
| 승인된 원본      | 후보와 승인이 여전히 유효한 경우에만 교체한다. 완료 상태와 원본이 같으면 완료 판정을 우선한다.                          |
| 어느 쪽과도 다름 | 쓰기를 차단하고 새 검증과 승인을 요구한다.                                                                              |
| 확인 불가        | 성공이나 롤백을 추정하지 않는다. 상태를 확인하기 전에는 쓰지 않는다.                                                    |

커밋 응답을 잃고 대상도 확인할 수 없거나 제3의 상태이면 `mutation_state="not_reported"`와 `request_new_validation_and_approval`을 반환한다. 커밋 완료가 확정된 뒤 프로파일 검증과 상태 조회가 실패하면 완료 근거와 `resume_verification`을 유지한다. 임시 파일 정리까지 실패하면 오류의 `context.cleanup_error`에서 정리 원인을 확인할 수 있다.

[합성 평가](../../src/hmda_reliability/incident_evaluation/)는 미확정 결과를 `target_mutated=None`으로 남긴다. 보고서에는 변경 여부가 `-`로 표시되고 백필은 `mutation_outcome_unknown`, 스키마 복원은 `in_target_transaction` 단계와 함께 재조회 근거를 남긴다. [위임 실행](../../src/hmda_reliability/reliability_ai/execution/service.py)은 영수증에 `not_reported`와 후속 조치를 보존한다.

백필 프로파일 검증 오류의 `context.execution_mutation_state`는 이번 호출의 교체 여부를, `context.target_state`는 실패 뒤 읽은 상태를 나타낸다. 프로파일 실패 뒤 기대 상태와 다르면 기존 `diverged_after_profile_failure`와 새 승인 안내를 유지한다. 원본으로 돌아간 경우와 제3의 상태는 `target_state`로 구분한다.

[승인](../../tests/reliability/test_backfill_approval.py), [경합](../../tests/reliability/test_backfill_locking.py), [시간 조건](../../tests/reliability/test_backfill_freshness.py), [정리 실패](../../tests/reliability/test_backfill_cleanup.py), [재실행](../../tests/reliability/test_backfill_replay.py), [실패 후 상태](../../tests/reliability/test_recovery_outcomes.py)와 [스키마 복원](../../tests/reliability/test_schema_recovery_executor.py)을 각각 검증한다. [시스템 사례](../../tests/data_operations/test_system_recovery_e2e.py)는 읽기 전용 판단부터 실제 dbt 재검증까지 연결한다.

## Synthetic Evaluation

[결측 급증 평가](../../src/hmda_reliability/incident_evaluation/null_spike.py)는 격리된 DB를 준비해 [읽기 전용 분석](../../src/hmda_reliability/data_operations/incident_lifecycle.py)을 호출한다. 결측 급증 여부는 [탐지기](../../src/hmda_reliability/reliability/assessment/detection/detector.py)가 판단한다. 평가기는 행 수가 보존되고 의도한 결함만 탐지됐는지 별도로 확인한다.

```mermaid
flowchart TB
    clean["Clean DB · baseline"] --> inspect["Analyze clean partition"]
    inspect --> inject["Inject nulls into disposable target"]
    inject --> detect["Analyze target and check defect"]
    detect --> candidate["Validate candidate"]
    candidate --> approve{"External approval?"}
    approve -->|No| stop["Keep defective target"]
    approve -->|Yes| recover["Approved backfill and replay"]
    recover --> verify["Analyze recovered target, then validate dbt"]
    verify --> result["Return case evidence"]
```

후보 검증 실패나 승인 거절 시 복구 전 결함이 남는다. 승인된 복구의 재실행은 이미 복구된 상태를 확인한다. [지연 평가](../../tests/reliability/test_freshness_delay_evaluation.py)에서 재실행 전에 후보가 만료되면 첫 변경을 기록하고 새 검증과 승인을 요청한다. 보고서 저장은 호출자가 별도로 요청한다.

평가 함수 자체를 같은 경로에서 다시 호출하면 결측 급증·지연·스키마 변경은 기존 파일을 보존하고 `ValueError`를 낸다. [행 수 감소 평가](../../tests/reliability/test_volume_drop_evaluation.py)는 같은 경로를 재사용할 수 있지만 대상이 작업 공간의 `clean.duckdb` 또는 `candidate.duckdb`와 같은 파일이면 쓰기 전에 거부한다. 복구와 재실행 이후 생애주기나 대상 검증이 실패하면 두 실행 결과와 현재 산출물 또는 관측 실패 근거를 확인하고 `resume_verification`에 따라 검증을 재개한다.

기존 `reliability` 루트, `reliability.evaluation` 패키지와 각 하위 모듈은 같은 평가 함수와 결과 타입을 제공한다. 구현은 [incident_evaluation](../../src/hmda_reliability/incident_evaluation/)에 있다. [공개 경로 검사](../../tests/reliability/test_evaluation_imports.py), [결측 급증 회귀 검사](../../tests/reliability/test_null_spike_evaluation.py)와 [시스템 복구 검사](../../tests/data_operations/test_system_recovery_e2e.py)에서 각각 import 순서, 실패 근거와 실제 데이터 상태를 확인한다.

## Public Surface

| Area               | Surface                                                                    |
| ------------------ | -------------------------------------------------------------------------- |
| Evidence / profile | table metadata, profile snapshot, table-state identity                     |
| Detection / impact | basic incident detection, dbt impact analysis                              |
| Remediation        | deterministic `RemediationDraft` creation                                  |
| Partition recovery | `RecoveryProposal`과 approval-bound backfill/re-validation                 |
| Schema recovery    | `SchemaRecoveryProposal`과 complete candidate 기반 exact table restoration |
| Evaluation         | volume/null/freshness/schema recovery vertical slices와 evaluation report  |

정확한 model field, API signature, threshold, serialization과 failure scenario는 canonical Spec과 [`reliability/__init__.py`](../../src/hmda_reliability/reliability/__init__.py)를 확인한다.

## Safety Boundaries

- Read-only lifecycle은 approval, candidate staging, recovery, dbt execution 또는 report write를 자동으로 수행하지 않는다.
- `RemediationDraft`와 validated recovery proposal은 다른 artifact다. Draft는 권고이고 proposal은 승인 가능한 exact mutation contract이며 concrete proposal type은 recovery scope에 따라 다르다.
- Approval은 해당 proposal의 incident, target, candidate, validated state와 mutation action에 결합된다.
- Content identity, freshness temporal state와 table schema/content state는 필요한 scope에서 독립 evidence로 검증한다.
- Mutation 뒤 verification이 실패하면 완료된 mutation을 숨기지 않고 replay/reconciliation evidence로 보존한다.
- Replay가 expected after-state를 확인하면 mutation을 반복하지 않고 verification을 재개한다.
- Disposable evaluation은 operational database를 암묵적으로 재사용하지 않는다.

## Contracts And Evidence

- Shared contracts: [`reliability-data-contracts`](../../openspec/specs/reliability-data-contracts/spec.md)
- Profile: [`reliability-profile-snapshots`](../../openspec/specs/reliability-profile-snapshots/spec.md)
- Detection: [`reliability-incident-detection`](../../openspec/specs/reliability-incident-detection/spec.md)
- Remediation: [`reliability-remediation-draft`](../../openspec/specs/reliability-remediation-draft/spec.md)
- Partition recovery: [`reliability-recovery-backfill`](../../openspec/specs/reliability-recovery-backfill/spec.md)
- Schema recovery: [`reliability-schema-recovery`](../../openspec/specs/reliability-schema-recovery/spec.md)
- Evaluation: [`reliability-evaluation-report`](../../openspec/specs/reliability-evaluation-report/spec.md)
- Executable specification: [`tests/reliability`](../../tests/reliability)

## Reading Order

1. [`reliability/__init__.py`](../../src/hmda_reliability/reliability/__init__.py)에서 public surface를 확인한다.
1. Read-only composition은 [`data_operations/incident_lifecycle.py`](../../src/hmda_reliability/data_operations/incident_lifecycle.py)를 읽는다.
1. 필요한 capability의 canonical Spec으로 이동해 exact requirement를 확인한다.
1. Safety boundary와 regression oracle은 [`tests/reliability`](../../tests/reliability)에서 확인한다.
