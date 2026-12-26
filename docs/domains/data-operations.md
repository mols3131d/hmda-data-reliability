---
title: "Data Operations: Application Execution Boundary"
description: "독립 application entry point의 request, 조합과 결과를 소유하는 Data Operations domain의 책임과 mutation/read-only 경계를 설명합니다."
categories:
  - data-operations
  - data-engineering
tags:
  - dbt
  - data-lineage
  - deterministic-validation
  - incident
---

# Data Operations: Application Execution Boundary

**`data_operations`는 독립 application entry point의 request, domain 호출 조합과 결과를 소유한다.** 전체 pipeline 순서는 소유하지 않으며 파일 파싱, DuckDB primitive, dbt model과 reliability rule은 owning domain에 위임한다.

> [!IMPORTANT]
> Reliability lifecycle은 domain state를 변경하지 않는 read-only analysis다. Data-plane 실행과 artifact promotion은 별도 mutation boundary를 가진다.

## Scope

| In scope                                                   | Out of scope                                             |
| ---------------------------------------------------------- | -------------------------------------------------------- |
| `DataOperationRequest`와 실행 결과 model                   | HMDA parsing·validation algorithm                        |
| raw load, quality gate와 dbt build의 application 호출 경계 | DuckDB helper와 dbt model 구현                           |
| candidate/current artifact adoption boundary               | reliability detection/remediation rule                   |
| read-only reliability lifecycle와 quality gate 실행 조합   | reliability policy, approval, recovery와 evaluation 실행 |

Normative stage execution과 lifecycle contract는 [`data-operations-stage-execution`](../../openspec/specs/data-operations-stage-execution/spec.md)과 [`data-operations-incident-lifecycle`](../../openspec/specs/data-operations-incident-lifecycle/spec.md)이 소유한다.

## Flows

```mermaid
flowchart TB
  request["DataOperationRequest"] --> raw["Raw Load"]
  request --> gate["All Bronze Partition Profiles"] --> policy["Reliability Quality Policy"]
  request --> locked["Mutation Lock"] --> recheck["Gate Revalidation"] --> build["dbt Build"] --> candidate["Candidate Artifacts"]
  candidate --> promotion["Explicit Promotion"] --> current["Current Projection"]
```

```mermaid
flowchart LR
    request["Request + Baseline"] --> lifecycle["Read-Only Lifecycle"]
    lifecycle --> profile["Current Profile"]
    profile --> detection["Detection"]
    detection --> impact["Impact"]
    impact --> draft["RemediationDraft"]
```

Data Operations의 각 entry point는 application 조합 경계이며 full-pipeline 순서는 소유하지 않는다. Data plane과 reliability analysis는 서로 다른 side-effect 경계를 가지고, quality gate와 incident lifecycle은 approval, recovery 또는 evaluation을 암묵적으로 연결하지 않는다.

## Public Entry Points

Python 호출자는 [공개 API](../../src/hmda_reliability/data_operations/__init__.py)에 같은 [DataOperationRequest](../../src/hmda_reliability/data_operations/request.py)를 전달한다. [Airflow 설정 변환](../../src/hmda_reliability/orchestration/config.py)은 명시한 경로·연도·파일·실행 여부를 우선한다. 환경에서는 DB와 원천 경로만 읽는다. `run_dbt_build` 필드는 [DAG](../../src/hmda_reliability/orchestration/dags/hmda_data_plane.py)가 분석 태스크의 실행 여부를 결정할 때 사용한다.

| 진입점                        | 읽는 요청 필드                                                                                                       | 변경 대상과 결과                                                                                      |
| ----------------------------- | -------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `load_raw_data`               | `source_root`, `source_year`, `source_file`, `database_path`, `raw_table_name`                                       | 해당 연도와 선택한 파일 범위의 Bronze 행을 교체한다. 발견한 파일 수와 적재 행 수를 반환한다.          |
| `evaluate_quality_gate`       | `database_path`, `raw_table_name`, `partition_column`, `source_year`, `asset_name`, `profile_columns`, `observed_at` | 읽기 전용으로 전체 Bronze와 요청 연도를 검사한다. Reliability가 품질 위반을 판정하면 중단한다.        |
| `run_dbt_build`               | `database_path`, `dbt_project_dir`, `dbt_profiles_dir`, `dbt_run_target_path`                                        | 별도 품질 검사 없이 dbt가 분석 테이블과 실행별 파일을 쓴다. 성공하면 후보 경로와 식별자를 반환한다.   |
| `run_quality_gated_dbt_build` | 품질 검사와 빌드의 입력을 모두 읽는다. 프로젝트와 프로필은 저장소 설정으로 한정한다.                                 | DB 잠금 안에서 다시 검사한 뒤 프로세스가 종료될 때까지 잠금을 유지한다. 성공 결과는 일반 빌드와 같다. |
| `promote_dbt_artifacts`       | `dbt_manifest_path`, `dbt_run_results_path`와 별도로 받은 성공 결과의 후보 경로·식별자                               | 별도 배타 잠금 안에서 후보를 다시 확인하고 현재 파일 두 개를 교체한다. 성공하면 `None`을 반환한다.    |

[`run_incident_lifecycle`](../../src/hmda_reliability/data_operations/incident_lifecycle.py)은 기준과 현재 근거를 비교하는 읽기 전용 진입점이다. `freshness_column`은 이 분석에서 사용하며 Bronze 품질 검사에는 전달하지 않는다.

## Failure Boundaries

| 중단 지점                              | 확인할 상태                                                                                                                        |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| 원천 검사 또는 교체 트랜잭션           | 기존 행을 보존한다. 검사 전에 스키마와 빈 테이블이 생길 수 있다.                                                                   |
| 잠금 안의 품질 재검사                  | `QualityGateError`로 중단한다. 실행 디렉터리는 이미 준비됐지만 dbt는 시작하지 않는다.                                              |
| dbt 실행 또는 후보 검증                | `DataOperationError`의 실행 경로에 실패한 진단 파일이 남을 수 있다. 현재 파일은 그대로다. 분석 테이블 변경 여부는 별도로 확인한다. |
| 후보 식별자 불일치 또는 파일 교체 실패 | 불일치하면 교체를 시작하지 않는다. 두 번째 교체까지 완료하지 못하면 이전 쌍 복구를 시도한다. 후보는 재검증할 수 있다.              |
| 두 파일 교체 후 잠금 해제 실패         | `DataOperationError`가 발생해도 새 파일 쌍이 남는다. 재시도 전 현재 쌍과 후보의 식별자를 대조한다.                                 |

## Safety Boundaries

- Incident lifecycle은 raw partition, approval state, recovery/evaluation output을 변경하지 않는다.
- Baseline/current가 같은 asset·partition을 식별하지 않으면 비교를 중단한다.
- 사고가 없으면 dbt 산출물이나 잠금 파일에 접근하지 않고 복구 제안 입력도 만들지 않는다.
- 사고가 있으면 [모든 사고의 영향 분석과 투영 식별자 계산](../../tests/data_operations/test_incident_lifecycle.design.md)을 한 번의 공유 잠금 안에서 수행한다. 잠금 획득에 실패하거나 작업 성공 후 잠금 해제에 실패하면 `DataOperationError.context["directory"]`에서 대상 디렉터리를 확인할 수 있다. 작업이 먼저 실패했다면 해제 오류가 겹쳐도 최초 오류를 보존한다.

## Reading Order

[runner.py](../../src/hmda_reliability/data_operations/runner.py)에서 호출할 단계와 잠금 범위를 먼저 찾는다. [공통 DB 잠금](../../src/hmda_reliability/data_platform/duckdb.py)은 적재·승인 백필·dbt 실행을 직렬화한다. 파일 승격은 [별도 잠금](../../src/hmda_reliability/data_platform/artifacts.py)을 사용한다. 호출자는 재검증과 복사 사이에 후보 파일을 수정하지 않아야 한다.

| 확인할 동작                  | 구현                                                                                                                                                         | 회귀 검증                                                                                                                                                  |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 요청 생성과 설정 우선순위    | [Python](../../src/hmda_reliability/data_operations/request.py) · [Airflow](../../src/hmda_reliability/orchestration/config.py)                              | [환경 변수](../../tests/data_operations/test_request.py) · [실행 인자](../../tests/orchestration/test_config.py)                                           |
| 원천 검증과 파티션 교체      | [HMDA 적재](../../src/hmda_reliability/hmda_data/ingestion/partition.py)                                                                                     | [잠금과 롤백 후 재시도](../../tests/data_operations/test_raw_load.py)                                                                                      |
| 전체 파티션과 요청 연도 판정 | [프로파일 구성](../../src/hmda_reliability/data_operations/quality_gate.py) · [품질 정책](../../src/hmda_reliability/reliability/assessment/quality_gate.py) | [다른 연도 오염과 요청 연도 누락](../../tests/data_operations/test_quality_gate.py)                                                                        |
| 잠금 안의 재검사와 후보 생성 | [dbt 실행](../../src/hmda_reliability/data_operations/dbt_build.py)                                                                                          | [호출 순서와 오류](../../tests/data_operations/test_dbt_runner.py) · [적재 및 승인 백필 경합](../../tests/data_operations/test_system_recovery_e2e.py)     |
| 후보 확인과 현재 파일 교체   | [파일 쌍 검증과 복구](../../src/hmda_reliability/data_operations/dbt_artifacts.py)                                                                           | [동시 승격](../../tests/data_operations/test_dbt_promotion.py) · [실제 dbt 실패와 재시도](../../tests/data_operations/test_dbt_failures.py)                |
| 태스크 의존 관계와 실행 근거 | [DAG](../../src/hmda_reliability/orchestration/dags/hmda_data_plane.py)                                                                                      | [태스크 순서와 자산 이벤트](../../tests/orchestration/test_airflow_dagrun.py) · [staging과 mart 고정 기대값](../../tests/dbt/test_analytics_foundation.py) |
