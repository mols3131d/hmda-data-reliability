---
type: plan
title: Data Lake Correctness Preparation Plan
description: Issue #306 데이터 레이크 정확성·복구 개선(#305, #293, #294, #295, #283)의 검증된 코드·Spec·실행 근거, 파일 소유권 분리, 프로세스 수준 락 검증 및 #303/#302 연계 계획.
tags:
  - data-lake
  - correctness
  - concurrency
  - duckdb
  - reliability
  - plan
---

# Data Lake Correctness Preparation Plan

## Goal

Issue `#306` 추적 하의 데이터 레이크 정확성·복구 개선 과제(`#305`, `#293`, `#294`, `#295`, `#283`)에 대해 현재 코드·정본 Spec·GitHub issue 원문·합성 재현 근거를 고정하고, 첫 안전한 vertical slice, 중복 파일/계약 소유권 분리, 프로세스 수준 lock/recovery 검증 계획, 그리고 `#303`(벤치마크) 및 `#302`(LLMOps 재설계) 연계를 정의한다.

> [!IMPORTANT]
> 본 문서는 **준비·계획 단계(non-canonical checkpoint)** 산출물이다. 제품 코드, 테스트, OpenSpec Change, 외부 GitHub 이슈/라벨 상태를 변경하지 않는다.

## Verified Issue Map And Status

| Issue | Verified Title & Scope | Current Investigation Status |
| --- | --- | --- |
| [`#306`](https://github.com/mols3131d/hmda-data-reliability/issues/306) | `tracking: 데이터 레이크 정확성·복구 개선` (`#293`, `#294`, `#295`, `#305`, `#283` + 동일 revision 통합 근거) | Issue 원문·코드·Spec 대조 완료 |
| [`#305`](https://github.com/mols3131d/hmda-data-reliability/issues/305) | `fix: DuckDB 연결 수명을 공통 mutation lock 안으로 통합` | **Run + Static confirmed** (connect-before-lock, lock-order inversion, `SIGKILL` recovery 재현) |
| [`#293`](https://github.com/mols3131d/hmda-data-reliability/issues/293) | `[Bug] Null-spike false positives for columns missing from the baseline` | **Static confirmed** (`detector.py:75-77`, `request.py:33-41`; issue 내 `detect_basic_incidents` 재현 기록 확인) |
| [`#295`](https://github.com/mols3131d/hmda-data-reliability/issues/295) | `[Bug] Non-finite freshness threshold crashes incident detection` | **Static confirmed** (`thresholds.py:16`, `detector.py:130`; issue 내 `OverflowError` 재현 기록 확인) |
| [`#294`](https://github.com/mols3131d/hmda-data-reliability/issues/294) | `[Bug] Full load accepts records with NULL source_year provenance` | **Run + Static confirmed** (`NULL source_year`, `activity_year` 불일치, replacement-after-validation 재현) |
| [`#283`](https://github.com/mols3131d/hmda-data-reliability/issues/283) | `refactor(data-operations): HMDA_RELIABILITY_SOURCE_YEAR 환경변수 제거 및 실행 인자 일원화` | **Static confirmed** (`request.py`, `orchestration/config.py`, `.env.example`, `data-operations-stage-execution/spec.md`) |

## Baseline Evidence

### Repository Baseline

- **Base Revision:** `main` (`bde331029413771883e7b4976f4122d4e0459942`), **Assigned Branch:** `agent/fix/plan-data-lake-correctness`
- **Verified Narrow Baseline:** 동일 `bde33102` 코드와 `.git` 가시성 환경에서 Lead가 `tests/data_platform`, `tests/hmda_data`, `tests/data_operations/test_dbt_runner.py`를 재실행해 **271 passed (10.75s)** 를 확인했다. 이는 이전 표준 sandbox 실행의 `267 passed, 4 failed`([`test_eda_evidence.py`](../../tests/hmda_data/eda/test_eda_evidence.py) `test_repository_revision_*` 4건의 `.git` 격리 실패)를 대체한다. `tests/reliability`, `tests/orchestration`, `test_system_recovery_e2e.py` 및 정적 검사는 구현 검증 범위로 남긴다.

### Run-Verified Reproductions (Session Scratch · Synthetic Temp DB)

아래 재현은 모두 **임시 session-scratch probe**(저장소 외부 임시 스크립트, 제품/테스트 파일 미추가)로 temp DuckDB·합성 CSV에서 실행해 확인한 결과다.

1. **`#305` Connect-before-lock failure:**
   - 절차: `spawn` 기반 2프로세스 중 Process 1이 `DuckDBConnectionManager(temp_db)`로 RW 연결을 유지한 상태에서, Process 2가 `load_raw_data()`([`runner.py`](../../src/hmda_reliability/data_operations/runner.py#L68-L98)) 경로와 동일하게 `DuckDBConnectionManager(temp_db)` 진입 후 `database_mutation_lock(temp_db)`을 요청한다.
   - 관찰·검증: Process 2는 `database_mutation_lock` 대기에 진입하지 못하고 `0.04s` 만에 `_duckdb.IOException: IO Error: Could not set lock on file ...: Conflicting lock is held`로 즉시 실패한다.
1. **`#305` Cross-process lock-order inversion:**
   - 절차: Process A는 `run_dbt_build` / `execute_approved_schema_recovery`([`runner.py`](../../src/hmda_reliability/data_operations/runner.py#L170), [`schema_executor.py`](../../src/hmda_reliability/reliability/remediation/recovery/schema_executor.py#L74-L79)) 순서대로 `database_mutation_lock(temp_db)`을 먼저 잡은 뒤 `DuckDBConnectionManager(temp_db)`를 연다. Process B는 `load_raw_data` 순서대로 `DuckDBConnectionManager(temp_db)` RW 연결을 먼저 연 뒤 `database_mutation_lock(temp_db)`을 요청한다.
   - 관찰·검증: Process A가 `.mutation.lock`을, Process B가 DuckDB RW 락을 보유한 역전 상태에서 Process A가 `0.2s` 만에 `_duckdb.IOException`으로 실패한다.
1. **`#305` Crash / SIGKILL recovery:**
   - 절차: Temp DB에 `2025` 파티션 적재 후 `partition_content_identity`를 기록한다. Child 프로세스가 `database_mutation_lock` 획득 후 `BEGIN TRANSACTION` → `DELETE` → empty `INSERT` 상태에서 `COMMIT` 전에 `SIGKILL`로 종료된다. 이후 부모 프로세스가 `database_mutation_lock`을 다시 획득하고 재연결해 `partition_content_identity`를 재계산한다.
   - 관찰·검증: 커널이 `fcntl.flock`을 회수해 `0.0s`에 락을 재획득했고 미완료 트랜잭션이 롤백되어 `partition_content_identity`가 사전 상태와 일치했다(`after == before`). `.mutation.lock` 파일은 디스크에 남는다(`exists=True`).
1. **`#294` Synthetic ingestion provenance & scope probes:**
   - `NULL source_year` 및 불일치 절차: 필수 컬럼과 `activity_year=2025`를 가진 1행 CSV `hmda_latest.csv`(연도 없음)와 `hmda_2024.csv`(파일명 연도 `2024`)를 각각 `load_hmda_loans_partition(..., 2025)`와 `load_hmda_loans(...)`에 투입한다.
   - 관찰·검증: [`_source_year_sql()`](../../src/hmda_reliability/hmda_data/ingestion/_source_query.py#L107-L113)의 파일명 4자리 정규식 `TRY_CAST` 때문에 `load_hmda_loans`가 `hmda_latest.csv`를 `source_year=None`으로 성공 적재하고 `hmda_2024.csv`를 `source_year=2024`(`activity_year=2025`와 불일치)로 적재한다.
   - 부수 관찰 (`source_file` scope): 서로 다른 디렉터리의 동명 파일(`d1/hmda_2025.csv`, `d2/hmda_2025.csv`)을 `source_file="hmda_2025.csv"`로 순차 적재하면 [`partition.py`](../../src/hmda_reliability/hmda_data/ingestion/partition.py#L422)의 `source_file_name = ?` 조건으로 앞 파일 행이 교체되어 최종 1행만 남는다.
   - Validation-after-replacement 관찰: 정상 CSV로 `load_hmda_loans` 적재 후 필수 컬럼이 누락된 CSV로 재호출하면 `HMDADataValidationError`가 발생하되 `raw.hmda_loans`에는 교체된 불완전 스키마(1행)가 남는다([`full_load.py`](../../src/hmda_reliability/hmda_data/ingestion/full_load.py#L40-L52)의 현행 계약).

### Static Findings And Decisions Needed

- **`#305` Caller-owned connection scope (Decision needed):** [`ApprovalBackfillValidator.execute()`](../../src/hmda_reliability/reliability/remediation/recovery/executor.py#L80-L134)와 `load_hmda_loans*`([`full_load.py`](../../src/hmda_reliability/hmda_data/ingestion/full_load.py#L32), [`partition.py`](../../src/hmda_reliability/hmda_data/ingestion/partition.py#L52))가 이미 열린 `connection`을 인자로 받는다. `runner.py:75`, `evaluation/*.py`, `reliability_ai/execution/service.py` 호출부를 포함한 연결 소유권 정리(path-managed entrypoint 도입 vs connection 인자 유지 범위)를 확정해야 한다.
- **`#293` Missing vs measured zero decision (Scoped to I2):** [`detector.py`](../../src/hmda_reliability/reliability/assessment/detection/detector.py#L75-L77)가 `request.baseline.null_rates.get(column, 0.0)`로 **미관측 baseline 컬럼**을 **실제 측정된 `0.0`** 과 동일하게 취급하며 [`DetectionRequest`](../../src/hmda_reliability/reliability/assessment/detection/request.py#L33-L41)는 컬럼 coverage 일치를 검사하지 않는다. 미관측 컬럼만 `_detect_null_spike`에서 건너뛸지 `DetectionRequest` 검증 단계에서 거부할지는 I2(`#295` → `#293`) 범위에서 호출자(`quality_gate.py`, `incident_lifecycle.py`, `evaluation/*`) 계약을 확인해 결정하며 `#305` 착수의 선행 조건으로 삼지 않는다. 두 경우 모두 **실측 `0.0`의 양의 증가 탐지**는 보존한다.
- **`#295` Non-finite threshold guard:** [`DetectionThresholds`](../../src/hmda_reliability/reliability/assessment/detection/thresholds.py#L14-L16)의 `freshness_max_age_minutes`가 `ge=0.0`만 검사해 `float("inf")`를 통과시키고 [`_detect_freshness_delay`](../../src/hmda_reliability/reliability/assessment/detection/detector.py#L130)의 `timedelta(minutes=...)`에서 `OverflowError`를 유발한다. `volume_drop_ratio`, `null_spike_delta`를 포함한 모든 numeric threshold에 유한수(`allow_inf_nan=False` / `math.isfinite`) 검증을 적용한다.
- **`#294` `source_year` mismatch decision (Scoped to I3):** [`table_state_builder.py`](../../src/hmda_reliability/reliability/assessment/profiling/table_state_builder.py#L43-L47)는 `source_year IS NULL`을 거부하지만 `full_load.py`는 `source_year` 유효성을 검사하지 않는다. `source_year=NULL` 차단과 별개로, **원천 `activity_year`와 파일명 기반 `source_year`가 불일치할 때 거부할지 허용·관측할지**는 I3(`#294`) 범위에서 독립 결정하며 `#305` 착수의 선행 조건으로 두지 않는다. `#294` constraint에 따라 기존 *validation-after-replacement* 계약은 검토 없이 바꾸지 않는다.
- **`#283` `HMDA_RELIABILITY_SOURCE_YEAR` removal:** [`request.py`](../../src/hmda_reliability/data_operations/request.py#L95), [`orchestration/config.py`](../../src/hmda_reliability/orchestration/config.py#L16), [`.env.example`](../../.env.example#L29), [`docs/development/environment-variables.md`](../../docs/development/environment-variables.md), [`openspec/specs/data-operations-stage-execution/spec.md`](../../openspec/specs/data-operations-stage-execution/spec.md#L37)와 테스트에서 `HMDA_RELIABILITY_SOURCE_YEAR`를 제거하고 명시적 실행 인자(`DataOperationRequest.source_year`, Airflow `Param("source_year")`)로 일원화한다.

## First Safe Vertical Slice

첫 안전한 vertical slice는 **`#305` Lock-Before-Connect Unification**이다.

1. **`load_raw_data` 경계 전환:** [`runner.py`](../../src/hmda_reliability/data_operations/runner.py#L68-L98)에서 `with database_mutation_lock(request.database_path):`를 `with DuckDBConnectionManager(request.database_path) as connection:` 바깥으로 올린다. 동일 프로세스·스레드 reentrancy(`_MUTATION_LOCK_OWNERSHIP`)가 이미 지원되므로 내부 `load_hmda_loans_partition`의 락 진입은 안전하게 중첩된다.
1. **Partition recovery 경계 정렬:** [`executor.py`](../../src/hmda_reliability/reliability/remediation/recovery/executor.py)의 `ApprovalBackfillValidator` / `execute_approved_backfill`이 `schema_executor.py`와 동일하게 **lock 획득 → 연결 open → 작업 → close → lock 해제** 소유권을 갖도록 경계를 정리하고 호출자(`evaluation/*.py`, `reliability_ai/execution/service.py`)와 정합성을 맞춘다.
1. **Process-level verification 고정:** `multiprocessing.get_context("spawn")` + `SIGKILL` 프로세스 테스트를 추가해 동시 적재·dbt·복구 경합에서 `duckdb.IOException` 0건과 실패·rollback·재시도 계약을 확인한다.

## File And Contract Ownership Split

| Stream | Exclusive Write Scope | Shared / Coordinated Contracts | Coordination Rule |
| --- | --- | --- | --- |
| **`#305` (Lock / Connection)** | `src/hmda_reliability/data_operations/runner.py` (`load_raw_data`), `src/hmda_reliability/reliability/remediation/recovery/executor.py`, process-level concurrency tests | `hmda_data/ingestion/*` connection contract, `reliability/evaluation/*`, `reliability_ai/execution/service.py`, `openspec/specs/data-operations-stage-execution/spec.md` | 첫 vertical slice로 즉시 착수(`#293`/`#294` 결정 대기 불필요); lock/connection 경계 합의 후 `#294` 착수 |
| **`#293` & `#295` (Detection)** | `src/hmda_reliability/reliability/assessment/detection/*`, `tests/reliability/test_basic_incident_detection.py` | `openspec/specs/reliability-incident-detection/spec.md`, `reliability/assessment/quality_gate.py` | **`#305`와 병렬 실행 가능.** 단 두 이슈가 동일 detector·테스트 파일을 공유하므로 레인 내부는 순차(`#295` → `#293`)로 진행 |
| **`#294` (Ingestion Provenance)** | `src/hmda_reliability/hmda_data/ingestion/full_load.py`, `_common.py`, `_source_query.py`, `tests/hmda_data/test_ingestion*.py` | `openspec/specs/hmda-data-ingestion/spec.md`, `table_state_builder.py` 계약 | `#305`의 lock/connection 경계 합의 후 착수; `activity_year` 불일치 정책은 이 레인에서 확정하고 기존 validation-after-replacement 계약 임의 변경 금지 |
| **`#283` (Env Unification)** | `src/hmda_reliability/data_operations/request.py`, `src/hmda_reliability/orchestration/config.py`, `.env.example`, `docs/development/environment-variables.md`, `tests/orchestration/test_config.py` | `openspec/specs/data-operations-stage-execution/spec.md`, `tests/data_operations/test_dbt_runner.py` | OpenSpec delta 필수; `#303`/`#306` 테스트·fixture의 env 의존 제거와 동기화 |

## Increments And Acceptance Criteria

| Increment | Scope | Acceptance Criteria (Observable) |
| --- | --- | --- |
| **I1 (`#305`)** | Lock-before-connect 연결 소유권(`load_raw_data`, caller-owned connection 기반 partition recovery) + 실제 프로세스 경합 + rollback/retry 검증 | `lock → open → work → close → unlock` 소유권 확립; 별도 프로세스의 DB 점유 중 적재·복구·dbt 조합에서 `duckdb.IOException` 없이 직렬 완료; 실패·rollback·재시도에서 기존 데이터 및 오류 계약 보존 |
| **I2 (`#295` → `#293`)** | 비유한 threshold 거부 + baseline 미관측 vs 실측 `0.0` 구분 | `DetectionThresholds`가 `Inf`/`NaN`을 입력 검증에서 거부하고 기존 `0`·양수 경계 유지; baseline 미관측 컬럼으로 `null_spike`를 생성하지 않고 실측 `0.0` 증가 탐지·`schema_drift`·`freshness_delay` 계약 유지 |
| **I3 (`#294`)** | `source_year=NULL` 적재 차단 및 `activity_year` 불일치 정책 확정·테스트 | `hmda.csv` 등 연도 추출 불가 입력이 `source_year=NULL`로 성공 적재되지 않음; 정상 연도 full-load 및 `activity_year` vs `source_year` 불일치 회귀 테스트 추가; validation-after-replacement 기존 계약 보존 |
| **I4 (`#283`)** | `HMDA_RELIABILITY_SOURCE_YEAR` env 제거 및 실행 인자 일원화 | `data_operation_request_from_environment()`와 `orchestration/config.py`에서 `HMDA_RELIABILITY_SOURCE_YEAR` 제거; `DataOperationRequest.source_year`와 Airflow `Param("source_year")` 정상 동작; OpenSpec/문서/테스트 일치 |
| **I5 (`#306` Integration)** | 동일 revision 통합 근거 확보 | `#293`·`#294`·`#295`·`#305`·`#283` 반영된 단일 revision에서 정상·incident·승인 거부·복구·재시도·재검증 전체 경로(`test_system_recovery_e2e.py`, `test_airflow_dagrun.py`, `openspec validate --all --strict`, `tach check`) 통과 |

## Process-Level Lock And Recovery Verification Plan

기존 [`tests/data_platform/test_duckdb.py`](../../tests/data_platform/test_duckdb.py)와 [`tests/hmda_data/test_ingestion_partition.py`](../../tests/hmda_data/test_ingestion_partition.py#L406-L476)는 `Thread` + `monkeypatch` 중심이므로 실제 DuckDB 파일 락과 `fcntl.flock` 프로세스 경합을 검증하지 못한다. 구현 단계에서 `multiprocessing.get_context("spawn")` 기반으로 아래 시나리오를 검증한다.

1. **Concurrent `load_raw_data()`:** 두 child 프로세스가 동일 DuckDB 파일에 서로 다른 partition 적재 → `IOException` 없이 직렬 완료, 양쪽 row 보존.
1. **Cross-stage contention (`load_raw_data` vs `run_dbt_build` / fake dbt lock holder):** 한 프로세스가 `.mutation.lock`을 잡고 DuckDB를 여는 동안 다른 프로세스가 `load_raw_data()` 대기 → `IOException` 없이 순차 실행.
1. **Recovery vs dbt/ingestion contention:** `execute_approved_backfill`과 `run_dbt_build` / `execute_approved_schema_recovery` 동시 실행 → stale-state 거부 또는 순차 검증 성공.
1. **Crash recovery (`SIGKILL`):** Child 프로세스가 트랜잭션 중간(`DELETE` 후 `COMMIT` 전)에 `SIGKILL` 종료 → OS `flock` 회수 후 부모/후속 프로세스가 deadlock 없이 재획득하고 `partition_content_identity` 보존.
1. **Failure / rollback / retry preservation:** lock 획득 실패·body 실패·rollback 후 재시도 시 기존 partition 데이터와 typed domain error 계약 보존.

## Cross-Stream Requirements (`#303`, `#302`)

- **To `#303` (`perf: pytest-benchmark 기반 데이터 레이크 벤치마크 구축`):**
  - `#303`의 단일 작성자 기준선은 `#305` 없이 준비 가능하나, **lock 경합 및 복구 성능 benchmark**는 `#305`의 연결 소유권·락 순서 확정 이후에 측정해야 `duckdb.IOException` 노이즈 없이 직렬 대기 비용을 측정할 수 있다.
  - `#303`의 synthetic workload 및 correctness oracle은 `#294`(유효한 `source_year` provenance)와 `#283`(`HMDA_RELIABILITY_SOURCE_YEAR` env 미사용, 명시적 `source_year` 전달)을 전제로 고정해야 한다.
- **To `#302` (`design: 데이터 레이크 LLMOps 재설계`):**
  - `#302`가 참조할 deterministic reliability/recovery의 **evidence·상태·오류 계약**은 `#305`(연결/락 오류 및 replay 경계), `#293`·`#295`(detection evidence/validation 계약), `#294`(`source_year` provenance 거부 계약)의 변경 사항을 반영해 조율해야 한다.
  - `reliability_ai/execution/service.py`가 `execute_approved_backfill`을 호출하므로 `#305`에서 연결 소유권 시그니처가 변경되면 `#302`와 인터페이스를 동기화한다.

## Next Step For Resuming

1. **Start `#305` immediately:** `#293` 미관측 baseline 정책이나 `#294` 불일치 정책을 선행 조건으로 대기하지 않고 `#305` 전용 OpenSpec Change를 열어 `runner.py` `load_raw_data` 락 순서, `ApprovalBackfillValidator` 연결 소유권 경계, `spawn`/`SIGKILL` 프로세스 테스트부터 착수한다.
1. **Parallel & sequenced lanes:** `#295` → `#293` detection 레인은 `#305`와 병렬로 진행(I2 내부에서 `#293` 정책 결정)하고, `#294`는 `#305`의 lock/connection 경계 합의 후 착수한다(I3 내부에서 `activity_year` 불일치 정책 결정).
1. **Implementation verification:** 각 구현 단계 및 `#306` 통합 단계에서 `tests/reliability`, `tests/orchestration`, `test_system_recovery_e2e.py`, `openspec validate --all --strict`, `tach check`를 실행한다.

## Observation Limits

- **Implementation-stage verification scope:** `tests/data_platform`, `tests/hmda_data`, `tests/data_operations/test_dbt_runner.py`의 **271 passed** baseline 외 `tests/reliability`, `tests/orchestration`, `test_system_recovery_e2e.py`와 정적 검사(`ruff`, `tach`, `openspec validate`)는 구현 검증 범위로 남아 있다.
- **Superseded sandbox observation:** 초기 표준 sandbox 실행의 `test_eda_evidence.py::test_repository_revision_*` 4건 실패는 `.git` 격리에 따른 세션 관찰 한계였으며 Lead의 동일 코드 재실행(271 passed)으로 대체됐다.
