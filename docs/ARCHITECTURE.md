---
title: "Architecture: Local HMDA Reliability Pipeline"
description: "로컬 HMDA 파이프라인의 시스템 흐름, 실행 경계, domain ownership과 approval-bound recovery 구조를 설명합니다."
categories:
  - data-engineering
  - reliability
tags:
  - airflow
  - dbt
  - duckdb
  - data-lineage
  - incident
  - recovery
---

# Architecture: Local HMDA Reliability Pipeline

**핵심 경계는 신뢰되지 않은 데이터의 분석 계층 진입 차단과 위험한 상태 변경의 분리다.**

로컬 HMDA 데이터를 DuckDB Bronze에 적재하고 dbt가 소비할 전체 Bronze 파티션이 read-only quality gate를 통과한 경우에만 Silver·Gold를 만든다. Analytics build는 database mutation lock 안에서 gate를 다시 확인한 뒤 같은 lock을 유지한 채 dbt를 시작한다.

Reliability lifecycle은 raw table과 dbt artifact를 읽어 incident evidence와 `RemediationDraft`를 계산하지만, 상태 변경은 검증된 recovery proposal에 대한 외부 승인 뒤 별도 recovery API에서만 수행한다.

[장애별 코드와 회귀 테스트](domains/OVERVIEW.md#goal-based-reading-paths)에서 품질 차단, 복구 재시도, AI 조사 실패 시 남는 상태를 확인할 수 있다.

## System Flow

```mermaid
flowchart TB
    files["HMDA CSV / Parquet"]

    subgraph data_plane ["Data Plane · Apache Airflow"]
        ingest["Bronze Ingestion"] --> bronze[("Bronze")]
        bronze --> gate{"Read-Only Quality Gate"}
        gate -->|pass| dbt["dbt build"] --> analytics["Silver / Gold"]
        gate -->|block| failed(["Task Failure"])
        dbt -.->|run-scoped evidence| candidate_artifacts["Candidate dbt Artifact Pair"]
        candidate_artifacts -->|validated promotion| current_artifacts["Current Artifact Projection"]
    end

    subgraph analysis_plane ["Read-Only Reliability"]
        lifecycle["Incident Lifecycle"] --> incident["Incident + Evidence"]
        lifecycle -.->|advisory only| draft["RemediationDraft"]
    end

    subgraph ai_plane ["Bounded AI Delegation"]
        live_harness["Native Dataset Experiment"] -->|bounded investigation| review["Reliability AI Investigation"]
        review -->|provider invocation| runtime["Runtime AI"]
        runtime --> provider["OpenAI-compatible Provider"]
        review -->|raw / turns / provenance| local_review["Local Investigation Artifacts"]
        local_review -.->|quality review| human_review["Human Evaluation"]
        delegated["Reliability AI Execution"] -->|same investigation| review
        caller["Trusted Caller + Task + Approved Request"] --> delegated
    end

    subgraph recovery_plane ["Approval-Bound Recovery"]
        proposal["Validated Recovery Proposal"] --> recovery["Recovery API"] --> verify["Re-validation"]
    end

    files --> ingest
    bronze -.->|read state| lifecycle
    current_artifacts -.->|read lineage / run evidence| lifecycle
    incident -.->|deterministic input| review
    draft -.->|advisory input| review
    incident -->|bind evidence + target| proposal
    recovery_candidate["Validated Recovery Candidate"] -->|bind candidate + before / after state| proposal
    proposal -->|exact proposal| approval["External Approval"]
    approval -->|authorize same proposal| recovery
    delegated -->|bound request through existing gates| recovery
```

`RemediationDraft`와 AI 보고·ActionProposal·상위 모델 Task는 실행 권한이 아니다. Approval은 exact validated recovery proposal에 결합된다. 위임 실행은 caller가 별도로 제공한 approved request의 사건·대상·범위 일치를 먼저 확인하고 기존 executor를 사용한다. Approved recovery는 같은 대상·상태·승인을 다시 검증한 뒤에만 mutation을 수행한다.

합성 실행은 `hmda_reliability.reliability_ai.evaluation.experiment`의 직렬 native Dataset task가 일반 API와 같은 조사를 호출한다. Langfuse는 Prompt·실험·관측·사람 평가 UI를, 프로젝트는 snapshot-bound read-only 도구·예산·구조 검증·원문 우선 로컬 근거를 소유한다. Profile snapshot과 current dbt projection은 구분한다. 명시적 setup과 반복 실행을 분리하며 관측 장애는 core 결과를 바꾸거나 재생성을 유발하지 않는다. 구조적 completed·SDK 반환·실제 원격 조회·사람 평가는 별도 근거다. SDK flush의 process 종료 상한은 보장하지 않는다. 절차는 [Reliability AI Evaluation](development/review-ai-evaluation.md)을 따른다.

Partition/freshness recovery는 `RecoveryProposal`, schema/table recovery는 별도 `SchemaRecoveryProposal` contract를 사용한다.

## Execution Boundaries

| Area                  | Rule                                                                                                                                                                                                    |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pipeline              | Airflow `hmda_data_plane` DAG은 Bronze 적재 후 read-only quality gate를 실행하고, 통과한 경우에만 dbt 분석을 실행한다.                                                                                  |
| Quality gate          | Data Operations가 전체 Bronze partition profile과 lock-bound dbt build를 조합하고 Reliability가 baseline, threshold, detector와 blocking 판정을 소유한다. Airflow는 task state만 조율한다.              |
| Reliability lifecycle | Read-only다. approval, recovery, evaluation 또는 report write를 수행하지 않는다.                                                                                                                        |
| Reliability AI        | 불변 사건의 제한된 조회·native Prompt·보고·로컬 근거를 소유한다. 위임 실행은 Task와 별도 approved request를 대조하고 기존 deterministic executor만 사용한다. 모델이 승인·mutation 권한을 만들지 않는다. |
| Runtime AI            | Review semantics를 알지 않고 provider-neutral settings, bounded invocation과 runtime error normalization만 소유한다.                                                                                    |
| Recovery proposal     | Incident evidence, 검증된 candidate와 target state를 mutation 전에 immutable contract로 묶는다. Concrete contract는 recovery scope에 따라 달라진다.                                                     |
| Approval              | Lifecycle 밖에서 결정하며 exact validated proposal에 결합된다.                                                                                                                                          |
| Recovery              | Approved proposal의 target/action/state를 다시 확인한 뒤 별도 API로 실행하고 재검증한다.                                                                                                                |
| Evaluation            | Synthetic case 결과와 recovery/replay evidence를 별도 API로 집계한다.                                                                                                                                   |

## Design Constraints

- lifecycle은 caller가 제공한 baseline을 받아 profile, detection, impact와 remediation draft만 계산한다.
- `reliability_ai`는 `reliability`와 `runtime_ai`를 사용할 수 있지만, `reliability`는 AI package를 import하지 않고 `runtime_ai`는 Reliability·Langfuse semantics를 import하지 않는다.
- Airflow는 원천 적재 → 품질 검사 → 분석 빌드만 조율한다. 사고 분석·승인·복구를 자동으로 실행하지 않는다. `orchestration`은 합성 평가와 AI 조사·모델 호출 패키지를 실행 의존성으로 가져오지 않는다.
- `RemediationDraft`와 validated recovery proposal은 다른 역할이다. Draft는 권고이고 proposal은 승인 가능한 exact mutation contract다.
- Partition/freshness recovery의 `RecoveryProposal`과 schema/table recovery의 `SchemaRecoveryProposal`은 각 scope의 state identity와 action을 독립적으로 고정한다.
- approval은 lifecycle 외부에서 결정하며 proposal과 다른 candidate, target state 또는 action에 재사용할 수 없다.
- ingestion과 dbt는 재실행 가능해야 하며 같은 partition의 중복 row를 만들지 않는다.
- candidate dbt evidence와 current last-known-good artifact projection은 분리하며 current projection 변경은 검증된 target에 한정한다.

## Incident Evaluation Dependencies

실선은 실행에 필요한 import다. 함수 안의 import도 포함한다. 점선은 기존 공개 이름을 요청할 때만 사용하는 호환 경로다.

```mermaid
flowchart TB
    root["reliability (public exports)"] -.-> legacy["reliability.evaluation"]
    legacy -.-> cases["incident_evaluation"]
    cases --> ops["data_operations"]
    cases --> rules["reliability (assessment, contracts, remediation)"]
    ops --> rules
```

운영 판단·복구 코드는 실행 시 Data Operations나 평가를 가져오지 않는다. Data Operations도 평가를 호출하지 않는다. 두 영역 모두 루트의 평가 이름을 경유할 수 없다. 기존 `reliability.evaluation` 모듈은 평가 API만 다시 노출한다. 합성 평가도 AI 패키지와 독립적이다. `TYPE_CHECKING` 안의 요청·결과 타입 참조는 실행 경로에 포함되지 않는다. [평가 실행 순서](domains/reliability.md#synthetic-evaluation)와 [의존 검사](development/tooling/tach.md#dependency-policy)를 구분한다.

## Domain Ownership Guides

Current capability의 normative contract는 [`../openspec/specs/`](../openspec/specs/)가 소유한다. 아래 domain 문서는 시스템 책임, 공개 surface와 비책임을 설명하는 durable guide이며 OpenSpec Spec을 대체하지 않는다.

| Need                                                     | Document                                        |
| -------------------------------------------------------- | ----------------------------------------------- |
| 원천 파일, Bronze 적재, descriptive EDA, 합성 결함       | [`HMDA Data`](domains/hmda-data.md)             |
| 실행 request, 결과, dbt build와 promotion                | [`Data Operations`](domains/data-operations.md) |
| DuckDB, dbt model·lineage, artifact projection primitive | [`Data Platform`](domains/data-platform.md)     |
| Incident, impact, remediation, recovery, evaluation      | [`Reliability`](domains/reliability.md)         |
| Bounded investigation·위임 보고·provenance               | [`Reliability AI`](domains/review-ai.md)        |
| Provider-neutral AI invocation과 settings                | [`Runtime AI`](domains/runtime-ai.md)           |
| Airflow DAG와 runtime config                             | [`Orchestration`](domains/orchestration.md)     |

## Project Scope

| In scope                                                     | Out of scope                                                                               |
| ------------------------------------------------------------ | ------------------------------------------------------------------------------------------ |
| 로컬 DuckDB, HMDA 적재, dbt model, reliability control plane | 원천 다운로드, lakehouse, 분산 처리                                                        |
| 승인된 recovery와 deterministic re-validation/evaluation     | human approval UI, 범용 자율 복구, 감사 시스템                                             |
| bounded AI 조사·승인 요청의 위임 조합·provider runtime       | 범용 autonomous agent, model gateway/router, AI가 생성한 mutation 권한                     |
| 로컬 Airflow data plane                                      | schedule, automatic retry, distributed executor, cloud 배포, production SLO, 장기 모니터링 |
