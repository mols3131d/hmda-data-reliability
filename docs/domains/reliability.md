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

Partition content recovery, freshness-bound recovery와 schema/table restoration은 대상 state가 다르지만 같은 원칙을 공유한다. **승인된 before/after state와 실제 target이 일치할 때만 mutation하고, 이미 expected state라면 mutation을 반복하지 않으며, 어느 쪽도 아니면 새 validation과 approval을 요구한다.**

Partition content와 freshness recovery는 `RecoveryProposal`과 `Approval`을 사용한다. Schema/table restoration은 별도 `SchemaRecoveryProposal`과 `SchemaRecoveryApproval`을 사용한다. 두 contract 계열은 exact target/candidate/state/action binding 원칙을 공유하지만 서로를 대체하지 않는다.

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

후보 검증 실패나 승인 거절 시 복구 전 결함이 남는다. 복구 뒤 대상 검증이 실패하면 이미 바뀐 상태와 실패 단계를 함께 반환한다. 승인된 복구의 재실행은 이미 복구된 상태를 확인한다. 평가 함수 자체를 같은 경로에서 다시 호출하면 결측 급증·지연·스키마 변경은 기존 파일을 보존하고 `ValueError`를 낸다. 행 수 감소는 같은 경로에서 평가를 다시 수행할 수 있다. 보고서 저장은 호출자가 별도로 요청한다.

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
