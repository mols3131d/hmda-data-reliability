---
title: "Domain Guides: Ownership And Reading Paths"
description: "HMDA Data Reliability의 domain별 책임과 비책임, 주요 데이터 흐름과 목적별 reading path를 정리합니다."
categories:
  - data-engineering
tags:
  - data-lineage
---

# Domain Guides: Ownership And Reading Paths

장애를 조사할 때는 **실패하기 직전에 무엇이 이미 바뀌었는지**부터 확인한다. 아래 경로는 코드와 검증 사례를 연결한다. 동작의 기준은 [OpenSpec 명세](../../openspec/specs/)다.

## Goal-Based Reading Paths

### Data Build

**품질 검사가 통과했는데 왜 dbt가 시작되지 않았나?** [Airflow 태스크](../../src/hmda_reliability/orchestration/dags/hmda_data_plane.py)의 `build_dbt_loan_analytics`는 빌드 설정을 확인한다. 빌드가 활성화되면 [실행 진입점](../../src/hmda_reliability/data_operations/runner.py)의 `run_quality_gated_dbt_build`가 데이터베이스 잠금 안에서 전체 Bronze를 다시 검사한다. 앞선 검사 이후 다른 쓰기가 발생할 수 있기 때문이다.

- 재검사에서 차단되면 dbt를 실행하지 않는다. [잠금과 실행 순서](../../tests/data_operations/test_dbt_runner.py)를 확인한다.
- 빌드가 성공하면 실행별 후보 파일이 생긴다. `promote_dbt_artifacts`가 별도로 현재 파일을 교체한다. [파일 두 개를 교체](../../src/hmda_reliability/data_operations/dbt_artifacts.py)하는 중 오류가 나면 [승격 검사](../../tests/data_operations/test_dbt_promotion.py)처럼 `manifest.json`과 `run_results.json`을 함께 확인한다. 두 번째 교체가 실패하면 기존 파일 쌍의 복원을 시도한다. 교체가 끝난 뒤 잠금 해제만 실패했다면 새 파일 쌍이 남는다.

### Approved Recovery

**복구 중 오류가 났다면 같은 데이터를 다시 써야 하나?** [사고 분석](../../src/hmda_reliability/data_operations/incident_lifecycle.py)은 원본을 읽어 조치 초안까지 만든다. 실제 변경은 외부에서 승인한 요청을 [백필 실행기](../../src/hmda_reliability/reliability/remediation/recovery/executor.py)의 `execute_approved_backfill`에 전달한 뒤에만 가능하다.

- 거절된 승인으로는 데이터를 변경할 수 없다. [시스템 테스트](../../tests/data_operations/test_system_recovery_e2e.py)에서 거절 전후의 행과 승인 후의 분석 결과를 확인한다.
- 커밋 응답을 받지 못하면 [별도 연결](../../src/hmda_reliability/reliability/remediation/recovery/committed_state.py)에서 실제 반영 여부를 확인한다. [재조회까지 실패](../../tests/reliability/test_recovery_outcomes.py)했다면 변경 여부는 미확정이다. 실행기는 호출자에게 새 검증과 승인을 요청한다. 이 응답만으로 기존 승인이 취소되지는 않는다.
- 커밋이 확인됐고 프로파일 검증만 실패했다면 완료 근거를 보존한다. [재시도](../../tests/reliability/test_backfill_replay.py)에서 같은 승인으로 요청해도 실행기는 현재 상태를 다시 읽는다. 승인된 복구 결과와 일치하면 파티션을 다시 교체하지 않고 검증을 이어 간다. 테이블 전체를 복원할 때는 [스키마 복구](../../src/hmda_reliability/reliability/remediation/recovery/schema_executor.py)의 승인 조건을 확인한다.

### Delegated Investigation

**승인이 있는데 AI 조사가 실패하면 복구가 실행되나?** [위임 진입점](../../src/hmda_reliability/reliability_ai/execution/service.py)의 `execute_delegated_task`는 조사 결과가 `completed`가 아니면 복구를 호출하기 전에 실패 보고를 반환한다. 이후 호출자가 독립 복구를 요청하면 복구 API가 승인과 대상 상태를 다시 대조한다.

- [조사 순서](../../src/hmda_reliability/reliability_ai/investigation/service.py)와 [필수 기록](../../src/hmda_reliability/reliability_ai/investigation/records.py)을 따라가면 응답 저장이 실패한 턴에서 왜 다음 도구를 호출하지 않는지 알 수 있다.
- [원문 보존 검사](../../tests/reliability_ai/test_investigation_retention.py)에서 저장되지 않은 응답의 전송 여부를, [위임 검사](../../tests/reliability_ai/test_execution_service.py)에서 실패 후 DB 상태와 독립 복구 결과를 확인한다.

## Ownership Map

| 담당 영역                                                  | 결정하거나 실행하는 일                                                         | 함께 볼 영역                                                                                  |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- |
| [Orchestration](orchestration.md)                          | Airflow 설정을 요청으로 변환하고 적재·품질 검사·빌드 순서를 정한다.            | 각 단계 실행은 Data Operations가 맡는다.                                                      |
| [HMDA Data](hmda-data.md)                                  | 원천을 검증하고 Bronze 파티션을 적재한다. 기술 통계와 합성 결함 파일도 만든다. | Silver·Gold 변환은 dbt 모델에 둔다.                                                           |
| [Data Operations](data-operations.md)                      | 적재와 품질 검사, dbt 실행과 승격, 읽기 전용 사고 분석의 진입점을 제공한다.    | 판정 규칙은 Reliability에 둔다.                                                               |
| [Data Platform](data-platform.md)                          | DuckDB 연결, dbt 모델과 계보, 산출물 식별 방법을 제공한다.                     | 어떤 후보를 승격할지는 호출자가 결정한다.                                                     |
| [Reliability](reliability.md)                              | 품질과 사고를 판정하고, 승인된 요청을 대조해 복구와 재검증을 실행한다.         | 승인은 외부에서 받는다.                                                                       |
| [Incident Evaluation](reliability.md#synthetic-evaluation) | 합성 사고별로 분석과 복구를 실행하고 결과를 집계한다.                          | [기존 평가 경로](../ARCHITECTURE.md#incident-evaluation-dependencies)는 호환을 위해 유지한다. |
| [Reliability AI](review-ai.md)                             | 제한된 도구로 사건을 조사하고 근거와 위임 결과를 기록한다.                     | 모델은 변경 권한을 부여할 수 없다.                                                            |
| [Runtime AI](runtime-ai.md)                                | 모델 제공자와 통신하고 응답과 오류를 공통 형식으로 변환한다.                   | 사건의 의미와 위임 정책은 Reliability AI에 둔다.                                              |

합성 사고를 검증할 때는 [결측 급증](../../tests/reliability/test_null_spike_evaluation.py), [행 수 감소](../../tests/reliability/test_volume_drop_evaluation.py), [수집 지연](../../tests/reliability/test_freshness_delay_evaluation.py)에서 각 유형의 재시도 조건을 확인한다. 세 유형이 공유하는 [복구 실패 판단](../../src/hmda_reliability/incident_evaluation/_recovery_failure.py)과 [보고서 집계](../../tests/reliability/test_evaluation_report.py)는 별도 책임이다.

실선은 호출 방향, 점선은 데이터와 근거의 흐름이다. [전체 실행 경계](../ARCHITECTURE.md)에는 분석과 승인을 분리하는 이유가 나온다.

```mermaid
flowchart TB
    orchestration["Orchestration<br/>Airflow DAG + config"] -->|delegates data-plane execution| operations["Data Operations<br/>request + execution boundary"]
    operations -->|source discovery + Bronze load| hmda["HMDA Data<br/>source + Bronze + EDA"]
    operations -->|dbt execution + projection use| platform["Data Platform<br/>DuckDB + dbt + artifact primitives"]
    operations -->|quality gate + read-only lifecycle| reliability["Reliability<br/>quality policy + incident + recovery"]
    evaluation["Incident Evaluation"] -->|read-only analysis| operations
    evaluation -->|approved recovery| reliability
    reliability -->|approved partition backfill| hmda
    hmda -.->|Bronze state| reliability
    platform -.->|dbt artifacts + lineage| reliability
    reliability -.->|Incident + Evidence + RemediationDraft| review["Reliability AI<br/>investigation + delegated reporting"]
    review -->|provider-neutral invocation| runtime["Runtime AI<br/>provider adapter + limits"]
    review -->|caller-approved request through existing gates| reliability
```
