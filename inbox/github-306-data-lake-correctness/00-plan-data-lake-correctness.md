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
| [`#305`](https://github.com/mols3131d/hmda-data-reliability/issues/305) | `fix: DuckDB 연결 수명을 공통 mutation lock 안으로 통합` | **Run + Static confirmed** (`repro_lock.py`, `repro_order.py`, `repro_kill.py`) |
| [`#293`](https://github.com/mols3131d/hmda-data-reliability/issues/293) | `[Bug] Null-spike false positives for columns missing from the baseline` | **Static confirmed** (`detector.py:75-77`, `request.py:33-41`; issue 내 `detect_basic_incidents` 재현 기록 확인) |
| [`#295`](https://github.com/mols3131d/hmda-data-reliability/issues/295) | `[Bug] Non-finite freshness threshold crashes incident detection` | **Static confirmed** (`thresholds.py:16`, `detector.py:130`; issue 내 `OverflowError` 재현 기록 확인) |
| [`#294`](https://github.com/mols3131d/hmda-data-reliability/issues/294) | `[Bug] Full load accepts records with NULL source_year provenance` | **Run + Static confirmed** (`repro_ingest.py` P1/P4; `_source_query.py`, `full_load.py`, `table_state_builder.py`) |
| [`#283`](https://github.com/mols3131d/hmda-data-reliability/issues/283) | `refactor(data-operations): HMDA_RELIABILITY_SOURCE_YEAR 환경변수 제거 및 실행 인자 일원화` | **Static confirmed** (`request.py`, `orchestration/config.py`, `.env.example`, `data-operations-stage-execution/spec.md`) |

## Baseline Evidence

### Repository Baseline

- **Base Revision:** `main` (`bde331029413771883e7b4976f4122d4e0459942`), **Assigned Branch:** `agent/fix/plan-data-lake-correctness`
- **Offline Narrow Test Run:** `tests/data_platform`, `tests/hmda_data`, `tests/data_operations/test_dbt_runner.py` 실행 결과 **267 passed, 4 failed** (표준 sandbox 내 `.git` worktree 포인터 미접근으로 인한 [`test_eda_evidence.py`](../../tests/hmda_data/eda/test_eda_evidence.py) `test_repository_revision_*` 4건만 실패).
- **Not Run in Prep:** `tests/reliability`, `tests/orchestration`, `tests/data_operations/test_system_recovery_e2e.py`, `ruff`, `tach`, `openspec validate`.

### Run-Verified Reproductions (Synthetic Temp DB)

1. **`#305` Connect-before-lock failure (`repro_lock.py`):**
   - `load_raw_data()`([`runner.py`](../../src/hmda_reliability/data_operations/runner.py#L68-L98))가 `DuckDBConnectionManager(request.database_path)`로 RW 파일 연결을 먼저 연 뒤 `load_hmda_loans_partition()`([`partition.py`](../../src/hmda_reliability/hmda_data/ingestion/partition.py#L76)) 내부에서 `database_mutation_lock`을 요청한다.
   - Process 1이 temp DB의 RW 연결을 유지한 상태에서 Process 2가 `DuckDBConnectionManager` 진입 시 `0.04s` 만에 `_duckdb.IOException: IO Error: Could not set lock on file ...: Conflicting lock is held`로 즉시 실패한다.
1. **`#305` Cross-process lock-order inversion (`repro_order.py`):**
   - Process A(`run_dbt_build` / `run_quality_gated_dbt_build` at [`runner.py`](../../src/hmda_reliability/data_operations/runner.py#L170), `execute_approved_schema_recovery` at [`schema_executor.py`](../../src/hmda_reliability/reliability/remediation/recovery/schema_executor.py#L74-L79))는 lock → DuckDB connect 순서이고, Process B(`load_raw_data`, `ApprovalBackfillValidator`)는 DuckDB connect → lock 순서다.
   - A가 `.mutation.lock`을 잡고 B가 DuckDB RW 락을 잡은 채 `.mutation.lock`을 대기하면 A가 `0.2s` 만에 `_duckdb.IOException`으로 실패한다.
1. **`#305` Crash / SIGKILL recovery (`repro_kill.py`):**
   - `BEGIN TRANSACTION` 후 `DELETE` + empty `INSERT` 상태에서 writer 프로세스를 `SIGKILL`로 종료하면 OS가 `fcntl.flock`을 즉시 회수해 후속 프로세스가 `0.0s`에 락을 재획득하며, 재오픈 시 미완료 트랜잭션이 롤백되어 `partition_content_identity`가 보존된다. `.mutation.lock` 파일은 디스크에 남는다(`exists=True`).
1. **`#294` Synthetic ingestion probes (`repro_ingest.py`):**
   - `P1`: [`_source_year_sql()`](../../src/hmda_reliability/hmda_data/ingestion/_source_query.py#L107-L113)는 `activity_year`가 아닌 파일명의 첫 4자리 정규식에 `TRY_CAST`를 적용한다. `hmda_latest.csv`(`activity_year=2025`)는 `source_year=None`으로 full load에서 `source_year=NULL` 적재가 성공하고, `hmda_2024.csv`(`activity_year=2025`)는 `source_year=2024`로 불일치 적재된다.
   - `P2` (additional observation): [`partition.py`](../../src/hmda_reliability/hmda_data/ingestion/partition.py#L422)의 `source_file` 필터는 `source_file_name = ?`(basename)만 비교하므로 다른 디렉터리의 동명 파일(`d1/hmda_2025.csv`, `d2/hmda_2025.csv`)이 서로 덮어쓴다.
   - `P4`: [`full_load.py`](../../src/hmda_reliability/hmda_data/ingestion/full_load.py#L40-L52)는 `CREATE OR REPLACE TABLE` 후 검증을 실행하므로 검증 실패 시 교체된 테이블이 남는다(`#294`가 임의 변경 금지로 명시한 현행 *validation-after-replacement* 계약).

### Static Findings And Decisions Needed

- **`#305` Caller-owned connection scope:** [`ApprovalBackfillValidator.execute()`](../../src/hmda_reliability/reliability/remediation/recovery/executor.py#L80-L134)와 `load_hmda_loans*`([`full_load.py`](../../src/hmda_reliability/hmda_data/ingestion/full_load.py#L32), [`partition.py`](../../src/hmda_reliability/hmda_data/ingestion/partition.py#L52))가 이미 열린 `connection`을 인자로 받는다. `runner.py:75`, `evaluation/*.py`, `reliability_ai/execution/service.py` 호출부를 포함한 연결 소유권 정리(path-managed entrypoint 도입 vs connection 인자 유지 범위)를 결정해야 한다.
- **`#305` Lock file truncation hardening (related static):** [`duckdb.py`](../../src/hmda_reliability/data_platform/duckdb.py#L70)의 `lock_path.open("w")`는 symlink 대상 truncation 위험이 있어 `O_NOFOLLOW` 등 안전 오픈 여부를 `#305` 범위에서 함께 검토한다.
- **`#293` Missing baseline column policy (Decision needed):** [`detector.py`](../../src/hmda_reliability/reliability/assessment/detection/detector.py#L75-L77)가 `request.baseline.null_rates.get(column, 0.0)`로 미관측 컬럼을 `0.0` 처리하며 [`DetectionRequest`](../../src/hmda_reliability/reliability/assessment/detection/request.py#L33-L41)는 컬럼 coverage 일치를 검사하지 않는다. 미관측 컬럼만 `_detect_null_spike`에서 건너뛸지, `DetectionRequest`에서 거부할지 기존 호출자(`quality_gate.py`, `incident_lifecycle.py`, `evaluation/*`) 계약을 확인해 확정해야 한다.
- **`#295` Non-finite threshold guard:** [`DetectionThresholds`](../../src/hmda_reliability/reliability/assessment/detection/thresholds.py#L14-L16)의 `freshness_max_age_minutes`가 `ge=0.0`만 검증해 `float("inf")`를 통과시키고 [`_detect_freshness_delay`](../../src/hmda_reliability/reliability/assessment/detection/detector.py#L130)의 `timedelta(minutes=...)`에서 `OverflowError`를 유발한다. `volume_drop_ratio`, `null_spike_delta`를 포함한 전 numeric threshold에 유한수(`allow_inf_nan=False` / `math.isfinite`) 검증을 적용해야 한다.
- **`#294` Provenance & mismatch policy (Decision needed):** [`table_state_builder.py`](../../src/hmda_reliability/reliability/assessment/profiling/table_state_builder.py#L43-L47)는 `source_year IS NULL`을 거부하는 반면 `full_load.py`는 `source_year` 유효성을 검증하지 않는다. 또한 `activity_year`와 파일명 `source_year` 불일치 시 거부/허용 정책과 *validation-after-replacement* 계약 보존 하의 target state 처리 방식을 구현 전 확정해야 한다.
- **`#283` `HMDA_RELIABILITY_SOURCE_YEAR` removal:** [`request.py`](../../src/hmda_reliability/data_operations/request.py#L95), [`orchestration/config.py`](../../src/hmda_reliability/orchestration/config.py#L16), [`.env.example`](../../.env.example#L29), [`docs/development/environment-variables.md`](../../docs/development/environment-variables.md), [`openspec/specs/data-operations-stage-execution/spec.md`](../../openspec/specs/data-operations-stage-execution/spec.md#L37)와 테스트에서 `HMDA_RELIABILITY_SOURCE_YEAR`를 제거하고 명시적 인자(`DataOperationRequest.source_year`, Airflow `Param("source_year")`)로 일원화한다.

## First Safe Vertical Slice

첫 안전한 vertical slice는 **`#305` Lock-Before-Connect Unification**이다.

1. **`load_raw_data` 경계 전환:** [`runner.py`](../../src/hmda_reliability/data_operations/runner.py#L68-L98)에서 `with database_mutation_lock(request.database_path):`를 `with DuckDBConnectionManager(request.database_path) as connection:` 바깥으로 올린다. 동일 프로세스·스레드 reentrancy(`_MUTATION_LOCK_OWNERSHIP`)가 이미 지원되므로 내부 `load_hmda_loans_partition`의 락 진입은 안전하게 중첩된다.
1. **Partition recovery 경계 정렬:** [`executor.py`](../../src/hmda_reliability/reliability/remediation/recovery/executor.py)의 `ApprovalBackfillValidator` / `execute_approved_backfill`가 `schema_executor.py`와 동일하게 **lock 획득 → DB 연결 → 작업 → close → lock 해제** 순서로 동작할 수 있도록 path 기반 진입점 또는 연결 소유권 경계를 정리하고 호출자(`evaluation/*.py`, `reliability_ai/execution/service.py`)를 맞춘다.
1. **Process-level verification 고정:** `multiprocessing.get_context("spawn")` + `SIGKILL` 프로세스 테스트를 추가해 동시 적재·dbt·복구 경합에서 `duckdb.IOException` 0건과 무결성 보존을 확인한다.

## File And Contract Ownership Split

| Stream | Exclusive Write Scope | Shared / Coordinated Contracts | Coordination Rule |
| --- | --- | --- | --- |
| **`#305` (Lock / Connection)** | `src/hmda_reliability/data_platform/duckdb.py`, `src/hmda_reliability/data_operations/runner.py` (`load_raw_data`), `src/hmda_reliability/reliability/remediation/recovery/executor.py`, `tests/data_platform/test_duckdb.py`, new process-level tests | `hmda_data/ingestion/*` connection contract, `reliability/evaluation/*`, `reliability_ai/execution/service.py`, `openspec/specs/data-operations-stage-execution/spec.md` | `runner.py`·`spec.md`·`ingestion/*` 변경 시 `#294`/`#283`과 순서 조율 |
| **`#293` & `#295` (Detection)** | `src/hmda_reliability/reliability/assessment/detection/*`, `tests/reliability/test_basic_incident_detection.py` | `openspec/specs/reliability-incident-detection/spec.md`, `reliability/assessment/quality_gate.py` | **두 이슈가 동일 detector·테스트 파일을 공유하므로 병렬 편집 금지.** 순차 실행(`#295` 입력 검증 → `#293` baseline 미관측 처리) 또는 사전 케이스 분리 후 진행 |
| **`#294` (Ingestion Provenance)** | `src/hmda_reliability/hmda_data/ingestion/full_load.py`, `_common.py`, `_source_query.py`, `tests/hmda_data/test_ingestion*.py` | `openspec/specs/hmda-data-ingestion/spec.md`, `table_state_builder.py` 계약 | `#305`의 ingestion connection 경계 확정 후 착수; 기존 validation-after-replacement 계약 임의 변경 금지 |
| **`#283` (Env Unification)** | `src/hmda_reliability/data_operations/request.py`, `src/hmda_reliability/orchestration/config.py`, `.env.example`, `docs/development/environment-variables.md`, `tests/orchestration/test_config.py` | `openspec/specs/data-operations-stage-execution/spec.md`, `tests/data_operations/test_dbt_runner.py` | OpenSpec delta 필수; `#303`/`#306` 테스트·fixture의 env 의존 제거와 동기화 |

## Increments And Acceptance Criteria

| Increment | Scope | Acceptance Criteria (Observable) |
| --- | --- | --- |
| **I1 (`#305`)** | Lock-before-connect (`load_raw_data`, `ApprovalBackfillValidator` / caller-owned connection 경계 정리), process-level tests | 두 프로세스 동시 `load_raw_data`, `load_raw_data`+`run_dbt_build` 교차, `execute_approved_backfill`+`run_dbt_build` 경쟁에서 `duckdb.IOException` 없이 직렬 완료; 실패·rollback·재시도에서 기존 데이터/오류 계약 유지; `SIGKILL` 후 후속 프로세스 락 재획득 및 무결성 유지 |
| **I2 (`#295` → `#293`)** | 비유한 threshold 거부 + baseline 미관측 컬럼 `null_spike` 오탐 수정 | `DetectionThresholds`가 `Inf`/`NaN`을 입력 검증에서 거부하고 기존 `0`·양수 경계 유지; baseline 미관측 컬럼이 `0.0` 대체로 `null_spike`를 생성하지 않으며 실측 `0.0` 증가 탐지·`schema_drift`·`freshness_delay` 계약 유지 |
| **I3 (`#294`)** | `source_year=NULL` 적재 차단 및 provenance/불일치 정책 명시 | `hmda.csv` 등 연도 추출 불가 입력이 `source_year=NULL`로 성공 적재되지 않음; 정상 연도 full-load 및 `activity_year` vs `source_year` 불일치 회귀 테스트 추가; validation-after-replacement 기존 계약 보존 |
| **I4 (`#283`)** | `HMDA_RELIABILITY_SOURCE_YEAR` env 제거 및 실행 인자 일원화 | `data_operation_request_from_environment()`와 `orchestration/config.py`에서 `HMDA_RELIABILITY_SOURCE_YEAR` 제거; `DataOperationRequest.source_year`와 Airflow `Param("source_year")` 정상 동작; OpenSpec/문서/테스트 일치 |
| **I5 (`#306` Integration)** | 동일 revision 통합 근거 확보 | `#293`·`#294`·`#295`·`#305`·`#283` 반영된 단일 revision에서 정상·incident·승인 거부·복구·재시도·재검증 전체 경로(`test_system_recovery_e2e.py`, `test_airflow_dagrun.py`, `openspec validate --all --strict`, `tach check`) 통과 |

## Process-Level Lock And Recovery Verification Plan

기존 [`tests/data_platform/test_duckdb.py`](../../tests/data_platform/test_duckdb.py)와 [`tests/hmda_data/test_ingestion_partition.py`](../../tests/hmda_data/test_ingestion_partition.py#L406-L476)는 `Thread` + `monkeypatch` 중심이므로 실제 DuckDB 파일 락과 `fcntl.flock` 프로세스 경합을 검증하지 못한다. 구현 단계에서 `multiprocessing.get_context("spawn")` 기반으로 아래 시나리오를 검증한다.

1. **Concurrent `load_raw_data()`:** 두 child 프로세스가 동일 DuckDB 파일에 서로 다른 partition 적재 → `IOException` 없이 직렬 완료, 양쪽 row 보존.
1. **Cross-stage contention (`load_raw_data` vs `run_dbt_build` / fake dbt lock holder):** 한 프로세스가 `.mutation.lock`을 잡고 DuckDB를 여는 동안 다른 프로세스가 `load_raw_data()` 대기 → `IOException` 없이 순차 실행.
1. **Recovery vs dbt/ingestion contention:** `execute_approved_backfill`과 `run_dbt_build` / `execute_approved_schema_recovery` 동시 실행 → stale-state 거부 또는 순차 검증 성공.
1. **Crash recovery (`SIGKILL`):** Child 프로세스가 트랜잭션 중간(`DELETE` 후 `COMMIT` 전)에 `SIGKILL` 종료 → OS `flock` 회수 후 부모/후속 프로세스가 deadlock 없이 재획득하고 `partition_content_identity` 보존.
1. **Failure/rollback preservation:** lock 획득 실패·body 실패·rollback 후 기존 partition 데이터와 typed domain error 계약 보존.

## Cross-Stream Requirements (`#303`, `#302`)

- **To `#303` (`perf: pytest-benchmark 기반 데이터 레이크 벤치마크 구축`):**
  - `#303`의 단일 작성자 기준선은 `#305` 없이 준비 가능하나, **lock 경합 및 복구 성능 benchmark**는 `#305`의 lock-before-connect 소유권 확정 이후에 측정해야 `duckdb.IOException` 노이즈 없이 직렬 대기 비용을 측정할 수 있다.
  - `#303`의 synthetic workload 및 correctness oracle은 `#294`(유효한 `source_year` provenance)와 `#283`(`HMDA_RELIABILITY_SOURCE_YEAR` env 미사용, 명시적 `source_year` 전달)을 전제로 고정해야 한다.
- **To `#302` (`design: 데이터 레이크 LLMOps 재설계`):**
  - `#302`가 참조할 deterministic reliability/recovery의 **evidence·상태·오류 계약**은 `#305`(락/연결 오류 및 replay 경계), `#293`·`#295`(detection evidence/validation 계약), `#294`(`source_year` provenance 거부 계약)의 변경 사항을 반영해 조율해야 한다.
  - `reliability_ai/execution/service.py`가 `execute_approved_backfill`을 호출하므로 `#305`에서 연결 소유권 시그니처가 변경되면 `#302`와 인터페이스를 동기화한다.

## Next Step For Resuming

1. **First command / step:** `agent/fix/plan-data-lake-correctness` 최신 상태 및 [`#305`](https://github.com/mols3131d/hmda-data-reliability/issues/305)의 caller-owned connection 정리 방식(`runner.py` 우선 + `ApprovalBackfillValidator` path-managed 경계)과 [`#293`](https://github.com/mols3131d/hmda-data-reliability/issues/293)·[`#294`](https://github.com/mols3131d/hmda-data-reliability/issues/294)의 미결 정책을 Lead와 확정한다.
1. 구현 시작 시 전용 OpenSpec Change를 생성(`openspec/`)하고 첫 vertical slice(`#305`)부터 test-first로 진행한다.
1. **Offline/narrow check venv:** 메인 워크스페이스 read-only venv(`/home/mols3131d/workspaces/hmda-data-reliability/.local/hmda-tool-policy.AkgbA9/venv/bin/python`)를 `PYTHONPATH=src:...`로 사용하되 수정·sync하지 않는다.

## Blockers And Environment Notes

- **Sandbox isolation:** 표준 sandbox는 worktree 외부 경로(`/home/mols3131d/workspaces/hmda-data-reliability/.git/worktrees/...`, `~/.ssh`, 네트워크)를 차단하므로 `git`·`gh`·원격 push는 승인된 sandbox 외부 실행(`BypassSandbox: true`)이 필요하다.
- **Local test provenance gap:** 본 준비 단계의 narrow pytest 실행은 sandbox 내 cache 경로를 사용해 `test_repository_revision_*` 4건이 `.git` 미접근으로 실패했고 `tests/reliability`·`tests/orchestration`·E2E는 미실행 상태다.
