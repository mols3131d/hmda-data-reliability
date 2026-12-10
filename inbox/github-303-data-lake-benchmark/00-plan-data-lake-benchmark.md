---
type: plan
title: "Data Lake Benchmark Preparation Plan (#303)"
description: "pytest-benchmark 기반 데이터 레이크 벤치마크의 첫 correctness-checked 증분, 측정 경계, baseline metadata, #305 비차단 전략, 연기 범위를 정리한 준비 단계 checkpoint다."
tags:
  - benchmark
  - pytest
  - duckdb
  - data-lake
---

# Data Lake Benchmark Preparation Plan (#303)

## Status

- **단계:** 준비·계획 완료. 구현(application/test/config 변경)은 시작하지 않았다.
- **Owner:** Issue #303, branch `agent/perf/plan-data-lake-benchmark` (base `main` `bde3310`). Owning ref와 이 exact path가 source identity다.
- **Blocker:** 계획 수준의 blocker 없음. 구현 착수 전 확인할 환경 제약은 [Resume](#resume)에 둔다.
- 이 문서는 non-canonical이다. 정본은 `pyproject.toml`, `docs/development/testing.md`, 각 Issue다.

## Current Baseline

Evidence 표기: **V** = 이번 세션에 파일·Issue를 직접 읽어 확인, **U** = 미확인.

| # | 사실 | 근거 | 상태 |
| --- | --- | --- | --- |
| 1 | #303 acceptance: 고정 seed·규모·분포·identity·정답 workload, pytest-benchmark, 반복별 초기 DB·setup 포함 여부·cache·oracle 명시, 시간·처리량과 별도 peak RSS/subprocess 측정, revision·도구·하드웨어·thread 기록과 초기 baseline 보존, 기본 suite와 고비용 실행 분리, 안정화 뒤 회귀 기준 결정. LLM 추론과 동시 실행 금지, 대규모 실데이터는 별도 범위 | `gh issue view 303` (read-only) | V |
| 2 | #305: `load_raw_data`가 lock 전에 연결을 열어 별도 프로세스 점유 시 `duckdb.IOException`. 연결 수명을 mutation lock 안으로 옮기는 변경. #306은 #305를 하위 acceptance로 포함하고 #303과 workload·정합성 기준을 공유한다. 대규모 실행·분산 플랫폼은 #306 범위 밖 | `gh issue view 305, 306` | V |
| 3 | 현재 `load_raw_data`는 `DuckDBConnectionManager`를 먼저 열고(`runner.py:75`), 내부 `load_hmda_loans_partition`이 연결된 DB path로 lock을 잡는다(`partition.py:76`). #305가 바꿀 순서가 정확히 이 지점이다 | [runner.py](../../src/hmda_reliability/data_operations/runner.py#L68-L75), [partition.py](../../src/hmda_reliability/hmda_data/ingestion/partition.py#L52-L76) | V |
| 4 | pytest 기본값: `--timeout=60 --strict-markers -m 'not memory and not stress'`. marker는 `unit/component/integration`(primary)과 `memory/stress`(resource). `memory`/`stress`를 쓰는 test는 현재 없다 | [pyproject.toml](../../pyproject.toml#L65-L72), `grep mark.(memory\|stress) tests` 결과 없음 | V |
| 5 | CI Lite는 `-m "not memory and not stress"`를 **CLI에 하드코딩**한다(CLI `-m`은 addopts의 `-m`을 대체). 전체·3개 이상 target은 `-n auto`(xdist) | [run_checks.py](../../scripts/ci/run_checks.py#L97-L110), [test_ci_pytest.py](../../tests/scripts/ci/test_ci_pytest.py), [testing.md](../../docs/development/testing.md#L83-L84) | V |
| 6 | `pytest-benchmark`는 `pyproject.toml`·`uv.lock` 어디에도 없다. dev group은 pytest `>=9.1.1,<10`, xdist, timeout 포함 | [pyproject.toml](../../pyproject.toml#L24-L47), `grep benchmark uv.lock` 결과 없음 | V |
| 7 | 기존 `synthetic` package는 **실제 HMDA source를 입력**으로 결함 Parquet을 만든다. 합성 base data 생성기가 아니다. 소형 합성 source는 test fixture가 DuckDB `COPY (SELECT ...)`로 만든다 | [synthetic/_source.py](../../src/hmda_reliability/hmda_data/synthetic/_source.py), [hmda_data/conftest.py](../../tests/hmda_data/conftest.py#L12-L21) | V |
| 8 | Bronze 필수 column: `activity_year, loan_purpose, action_taken, loan_amount, income, state_code, county_code`. 적재는 partition replace(DELETE+INSERT, 단일 transaction) | [_common.py](../../src/hmda_reliability/hmda_data/ingestion/_common.py#L16-L25), [partition.py](../../src/hmda_reliability/hmda_data/ingestion/partition.py) | V |
| 9 | 정합성 oracle 후보: `partition_content_identity`(row order·`ingested_at` 무관 sha256, duplicate 구분)가 public export다 | [identity.py](../../src/hmda_reliability/hmda_data/ingestion/identity.py#L36) | V |
| 10 | Quality gate는 read-only 연결에서 partition별 profile snapshot을 계산한다. dbt는 subprocess이며 profile `threads: 4`, 출력은 `dbt_run_target_path`(기본 `dbt/target/...`) | [quality_gate.py](../../src/hmda_reliability/data_operations/quality_gate.py#L23-L33), [profiles.yml](../../dbt/profiles.yml), [runner.py](../../src/hmda_reliability/data_operations/runner.py#L158-L170) | V |
| 11 | Peak RSS 방법의 기존 지침: `/usr/bin/time -v` 관측 + 실제 hard limit, 같은 fixture 3회, 결과 invariant(row count·합계·partition별 count), 환경 정보 동반 저장 | [OOM guide §7-§9](../../docs/references/python-data-pipeline-oom-testing-guide.md) | V |
| 12 | `data/raw/hmda`·`data/samples/hmda`는 비어 있다(gitignored). 실데이터 의존 없이 합성 workload만 가능 | `ls data/*` | V |
| 13 | 이 worktree에는 `.venv`가 없고 sandbox PATH에 `uv`가 없으며 `mise.toml` 파싱이 sandbox에서 실패한다. pytest·duckdb를 실행해 보지 못했다 | `ls .venv`, `which uv`, `mise which uv` | V (실행 검증은 U) |
| 14 | pytest-benchmark 공식 `pedantic` 규격: `benchmark.pedantic(target, args=(), kwargs=None, setup=None, teardown=None, rounds=1, warmup_rounds=0, iterations=1)`. 공식 문서 기준 `setup`과 `teardown(*args, **kwargs)`는 **warmup round와 측정 round 각각**에서 timing 밖으로 호출되며 `teardown`은 `setup`이 반환한 것과 같은 `args`/`kwargs`를 받는다. **`setup`을 쓸 때는 `args`, `kwargs`, `iterations`를 함께 전달할 수 없다**(round당 `iterations=1` 고정). `--benchmark-json`, `--benchmark-storage`, `--benchmark-compare-fail`, `--benchmark-disable/--benchmark-only`가 있으며 `xdist` 활성 시 자동 비활성화된다. PyPI 최신 릴리스 기준 `5.3.x`(Python `>=3.10`) | [pedantic](https://pytest-benchmark.readthedocs.io/en/latest/pedantic.html), [usage](https://pytest-benchmark.readthedocs.io/en/latest/usage.html), [PyPI](https://pypi.org/project/pytest-benchmark/) | **V/U** (공식 문서 확인, 별도 timing-only runtime 실험은 I1 pending) |

## Decisions

### Verified

- Benchmark를 default/CI suite와 분리하려면 `addopts`뿐 아니라 CI의 하드코딩 `-m` 식도 함께 고려해야 한다(근거 4·5). 어느 쪽만 바꾸면 CI에서 benchmark가 실행되거나 반대로 선택 시 의도가 깨진다.
- 정합성 oracle은 production helper가 아니라 source 파일에서 독립 계산한 값이어야 한다. 그렇지 않으면 적재 결함이 oracle에도 반영된다.

### Proposed

| 주제 | 제안 | 대안과 이유 |
| --- | --- | --- |
| Marker | 새 resource marker `benchmark` 추가, default `-m`과 CI `-m`을 `not memory and not stress and not benchmark`로 정렬 | `#303`의 opt-in benchmark 범위에 포함된 I1 제안 변경(별도 승인 blocker 아님). `stress` 재사용은 의미 불일치, `tests/` 밖 `benchmarks/`는 marker·배치 규칙을 벗어난다 |
| 위치 | `tests/data_operations/benchmark/`(`workload.py`, `test_workload.py`, `test_raw_load_benchmark.py`) | Workload가 `data_operations` public API를 구동하고 Bronze→gate→dbt를 가로지르므로 pipeline 실행 owner에 둔다 |
| 첫 benchmark 대상 | 비경합(uncontended) `load_raw_data(DataOperationRequest)` public 경계(파일 DB, 새 path) | 내부 `load_hmda_loans_partition`을 직접 호출하면 #305가 caller-owned connection 경계를 정리할 때 깨질 수 있다. 경합·복구·내부 경계 측정은 #305/#306 계약 정렬 후로 연기 |
| Dependency | `pytest-benchmark` dev group 추가, repo 규칙(`>=x,<major`)에 맞춰 version 선택, `uv.lock` 갱신 | `#303`에 이미 명시된 도구의 I1 제안 변경(별도 승인 blocker 아님). 구현 시 `uv lock` 결과로 확정 |
| 반복 상태 | round마다 `setup`에서 새 임시 DB 파일 준비, source 파일은 session 전에 1회 생성 | 누적 상태 편향 제거 |
| Baseline 보존 | JSON은 `artifacts/benchmarks/`(gitignored)에 저장하고 요약 표·metadata·명령만 inbox report로 남긴다 | JSON은 machine-specific이며 크기·소음이 크다. 비교용 원본이 필요하면 사용자 결정 |

## First Benchmark

**목표:** 가장 작은, 비경합(uncontended) 상태에서 정답이 검증되는 end-to-end 측정 하나(Increment I2~I3). Workload `W0 = raw-load-small`.

### Workload Definition

- 합성 source: Parquet 1개 파일, 단일 `activity_year == source_year`(예: 2025). 연도 불일치 데이터는 #294 provenance 검증과 충돌할 수 있어 쓰지 않는다.
- 생성: DuckDB `range(N)` + **정수 산술 식만** 사용. 난수·`hash()`·시간 의존을 쓰지 않아 DuckDB 버전과 무관하게 재현된다. "seed"는 식에 섞는 명명된 정수 offset이며 metadata에 기록한다.
- 분포(초안): `state_code` 고정 5개 순환 + county는 state별 고정 목록, `loan_purpose`·`action_taken`은 고정 가중 순환, `loan_amount`·`income`은 `(i*p) % m` 형태, **필수 column에 NULL 없음**. NULL 없음은 #293(미관측 column null-spike 오탐) 변경과 독립이다.
- 규모: 기본 correctness는 N=1,000, benchmark는 N=50,000부터 시작(실행 시간 약 1초 미만을 목표로 한 초기 가정이며 U).

### Shared Oracle

`#303`과 `#306`이 공유하는 정합성 기준으로, 구현과 무관하게 동일한 불변식(invariant)을 검증한다.

1. **Source 기준선(Closed-form/참조 구현):** 소규모 N에서 pure Python 참조 루프가 row count, `sum(loan_amount)`, `sum(income)`, `state_code`별 count를 계산한다. 이 값과 생성된 source Parquet 집계가 일치함을 default suite에서 증명한다(builder 결정성 검증).
1. **적재 결과 대조:** 적재 후 새 read-only 연결로 Bronze의 같은 fingerprint(count, `sum(loan_amount)`, `sum(income)`, `state_code`별 count)가 source 집계와 같고, `RawLoadResult.hmda_loans_row_count == N`이며 모든 row의 `source_year` provenance가 요청값과 일치함을 확인한다. 결과 모델·SQL 조회는 public 계약만 사용한다.
1. **멱등·교체 identity:** 같은 partition 재적재가 row 중복 없이 `partition_content_identity.digest`를 유지하고, 내용을 한 행 바꾼 source는 digest와 aggregate를 바꾼다.

### Fixture and Measurement Boundaries

| 구분 | 내용 |
| --- | --- |
| session 전(untimed) | source Parquet 생성·expected fingerprint 계산. 이후 read-only 입력으로 재사용 |
| `setup()` (untimed, round마다) | 새 임시 DB 경로(`tmp_path`) 준비 후 `((request,), {})` 반환. `replace` 시나리오는 동일 partition 사전 적재까지 수행 |
| **timed target** | `load_raw_data(request)` 1회 = 연결 open + lock + schema 준비 + stage + replace + close |
| `teardown(request)` (untimed, round마다) | `setup`이 넘긴 동일 `request`의 DB에 Shared Oracle(oracle 1·2, `replace`는 3의 비증복/digest 검증 포함)을 수행한 뒤 임시 DB·`.wal`·`.mutation.lock` 파일 삭제. 실패 시 benchmark round 실패 처리(fail-path 중단 시에는 pytest `tmp_path` fallback 정리 의존) |
| `pytest-benchmark` 호출 | `benchmark.pedantic(run_raw_load, setup=setup, teardown=teardown, rounds=5, warmup_rounds=1)` (`setup` 사용 시 공식 규격상 `args`/`kwargs`/`iterations` 미지정, `iterations=1` 고정. warmup round와 측정 round 각각에서 `setup`/`teardown`이 호출됨) |
| cache 조건 | OS page cache **warm**(warmup round 포함), cold cache는 root 권한이 필요해 이번 범위 밖. 이 조건을 metadata에 명시한다 |
| 시나리오 | `cold-db`(새 DB 파일)와 `replace`(기존 partition 교체) 두 가지만. 모두 단일 프로세스 비경합 실행 |
| `extra_info` | workload id, N, seed, source bytes, scenario, fingerprint. 처리량(rows/s)은 report 단계에서 `N / mean`으로 계산한다 |

> 시간만 측정한다. 이 증분에서 peak RSS는 측정하지 않는다. pytest process 안의 RSS는 test 순서와 allocator에 오염되어 benchmark 값으로 부적합하다(근거 11, I5).

## Baseline Metadata

Baseline 파일과 요약에 함께 기록할 항목(제안). pytest-benchmark JSON의 machine/commit info로 얻을 수 있는 부분은 I1에서 실제 출력으로 확인한 뒤 부족분만 hook으로 보강한다(U).

- revision SHA, dirty 여부, branch, `uv.lock` hash, Python·pytest·pytest-benchmark·duckdb·pyarrow·polars(·dbt) 버전
- CPU 모델·논리 core 수, 총 메모리, OS/커널, WSL 여부, 임시 디렉터리 filesystem 종류
- DuckDB `threads`·`memory_limit` 실제 값(새 연결에서 `current_setting`), dbt profile `threads: 4`
- workload id·N·seed·fingerprint, 실행 명령, 실행 전 load average와 동시 프로세스 점검 결과
- 측정 일시와 round 구성

## Resource Isolation

- 같은 머신에서 LLM 추론·다른 pytest·dbt·Airflow를 동시에 실행하지 않는다(#303 Context). 실행 전 `scripts/wsl-status.sh` 또는 `uptime`으로 상태를 기록한다.
- 실행은 xdist 없이(`-n 0` 상당) 한다. timing을 보고할 때는 `--benchmark-disable`을 사용하지 않으며, `xdist` 활성 시 benchmark가 자동 비활성화되는 점도 피한다(근거 14).
- 기본 `--timeout=60`은 benchmark 한 test에 짧을 수 있어 benchmark 명령에서 별도 timeout을 명시한다.
- 임시 DB·source는 pytest `tmp_path`(Linux 로컬 disk)만 쓰고 `data/`와 `dbt/target`을 건드리지 않는다. dbt 증분에서는 `dbt_run_target_path`도 임시 경로로 돌린다.
- DuckDB thread 수는 `DuckDBConnectionManager`에 설정 knob이 없어 기본값(전체 core)을 쓴다. 고정이 필요해지면 별도 src 변경이므로 이 범위 밖에서 판단하고, 지금은 기록만 한다.

## Decoupling from #305 and #306 Alignment

- **비차단 선행 범위:** 첫 비경합 합성 슬라이스(`W0`)는 단일 프로세스에서 public 경계 `load_raw_data(DataOperationRequest) -> RawLoadResult`와 `partition_content_identity`만 사용하므로 `#305` 완료 없이 독립 진행할 수 있다.
- **Seam:** 적재 호출은 workload module의 단일 `run_raw_load(request)` adapter 하나로만 한다. #305 또는 #283(`source_year` 실행 인자 일원화)이 호출 형태를 바꾸면 이 adapter와 request 생성만 고친다.
- **경합·복구 측정 연기:** #305의 연결·lock 수명 통합(별도 프로세스 DB 점유 경합, lock 대기)과 #306의 복구·실패·rollback·재시도 측정은 두 이슈의 계약이 정렬된 뒤 후속 증분으로 수행한다.
- **Baseline 해석:** 현재 revision `bde3310`의 측정은 #305 **이전** 기준선이다. #305 병합 뒤 같은 workload fingerprint로 재측정해 전·후 비교 쌍으로 기록하며, 구조 변경 때문에 생긴 차이를 회귀로 오판하지 않도록 기록에 revision을 항상 포함한다.
- **File 충돌 위험:** 계획된 변경 파일은 `pyproject.toml`, `uv.lock`, `scripts/ci/run_checks.py`, `tests/scripts/ci/*`, `docs/development/testing.md`·`test-design.md`, `tests/data_operations/benchmark/**`다. `src/**`는 수정하지 않으므로 #305(`runner.py`, `duckdb.py`, 적재 경로)와 직접 충돌하지 않는다. 의존성 변경은 `uv.lock`에서 병합 충돌이 날 수 있어 마지막에 rebase한다.
- **#306 계약 보존:** production evidence·상태·오류 계약을 바꾸지 않는다. 합성 데이터는 `activity_year == source_year`, 필수 column NULL 없음, freshness 미사용으로 #293·#294·#295 변경과 독립이다.

## Increments

| ID | 증분 | Acceptance | 의존 |
| --- | --- | --- | --- |
| I0 | 이 계획 | 근거·결정·재개 지점이 기록되고 branch에 push됨 | - |
| I1 | 도구·분리 | `pytest-benchmark`가 locked 환경에 설치되고 `benchmark` marker 등록. default `uv run pytest`와 CI `-m`에서 benchmark가 선택되지 않음을 `--collect-only`와 `tests/scripts/ci` 갱신 test로 증명. 별도 timing-only runtime 실험(현재 pending)으로 `warmup_rounds` + measured `rounds` 각각의 `setup`/`teardown(*args, **kwargs)` 호출, `iterations=1` 제약, fail-path fallback `tmp_path` 정리, timing 보고 시 `--benchmark-disable`·`xdist` 회피를 확인 | - |
| I2 | W0 builder + Shared Oracle | `test_workload.py`(marker `component`, default suite)가 결정성·fingerprint·Shared Oracle 1~3을 통과. `W0`는 `src/` 변경 없이 비경합 `load_raw_data`로 적재 | I1 일부(builder test는 I1과 독립 가능) |
| I3 | 첫 benchmark + baseline | `uv run pytest -m benchmark --benchmark-json=artifacts/benchmarks/<rev>.json ...`가 `cold-db`·`replace` 두 시나리오에서 `teardown` 내 Shared Oracle을 통과하고 JSON을 생성. 3회 독립 session 결과·metadata·명령을 inbox report로 기록 | I1, I2 |
| I4 | Workload 확장 | 다중 partition 교체, profile/quality gate(`evaluate_quality_gate`, read-only라 DB 재사용 가능), dbt build(subprocess, 임시 run target)를 추가하고, **경합(lock 대기)·복구(`execute_approved_backfill`)**는 #305/#306 계약 정렬 뒤 별도 증분으로 추가 | I3, 경합·복구는 #305/#306 |
| I5 | 자원·규모·회귀 기준 | 아래 Deferred | I3 이후 |

각 증분은 Shared Oracle 통과 없이 timing만 있는 benchmark를 만들지 않는다.

## Deferred

- **경합·복구 workload:** #305(lock-before-connect 및 caller-owned connection 경계)와 #306(오류·rollback·재시도·복구 계약) 정렬 후 측정.
- **규모 ladder**(N 증가, 다중 파일/연도)와 대규모 실데이터: #303·#306이 모두 별도 실행 범위로 분리했다. 기본 suite 밖의 명시적 실행으로만 한다.
- **Peak RSS·subprocess 자원:** `/usr/bin/time -v`(또는 `RUSAGE_CHILDREN`)로 별도 subprocess 실행을 감싼다. 같은 fixture 3회, 최대값 기록, 실제 hard limit(systemd/container)과 결과 invariant 동반(근거 11). 어느 marker(`memory`와의 관계)를 쓸지는 이때 결정한다.
- **Cold cache** 측정(권한 필요), SSD·tmpfs 비교, CSV vs Parquet source 비교.
- **회귀 임계값:** 숫자를 지금 정하지 않는다. 같은 host에서 독립 session 3회 이상의 변동(CV)을 본 뒤 소음의 몇 배로 정할지 결정한다(제안). `--benchmark-compare-fail`과 CI 편입(공유 runner는 소음이 커서 기본적으로 non-required) 여부도 그때 판단한다.
- DuckDB thread·memory 고정 knob 도입(별도 src 변경).

## Resume

1. **첫 단계(I1 착수 전):** 표준 환경 복원(`uv sync --locked`; 실행 환경에서 실제로 프롬프트가 뜨는 경우에만 승인 확인). 이후 확인:
   `uv run pytest --collect-only -q -m 'not memory and not stress' tests/data_operations`
1. `main`이 #305·#307 등으로 진행했는지 `git fetch` 후 base를 재확인하고 필요하면 rebase한다(공개 history가 아직 없을 때만).
1. 시작 파일: [pyproject.toml](../../pyproject.toml), [run_checks.py](../../scripts/ci/run_checks.py), [test_ci_pytest.py](../../tests/scripts/ci/test_ci_pytest.py), [testing.md](../../docs/development/testing.md).

### Session Environment Constraints

- 이 worktree의 `.git`은 sandbox 밖 `~/workspaces/hmda-data-reliability/.git/worktrees/...`를 가리켜 git과 GitHub read-only 조회(`gh issue view`)는 승인된 sandbox 밖 실행으로 수행했다. repo 파일 편집·조회는 sandbox 안에서 가능했다.
- 별도 timing-only runtime 실험 및 `pytest`/`duckdb` 실행은 이번 준비 단계에서 수행하지 않았으며 I1 pending으로 남긴다(N=50,000 실행 시간 가정 포함 미검증).

## References

- [Testing Guide](../../docs/development/testing.md), [Test Design](../../docs/development/test-design.md), [tests/AGENTS.md](../../tests/AGENTS.md)(config·dependency·CI는 tests-only agent의 write boundary 밖이므로 I1은 #303 범위의 별도 변경으로 다룬다)
- [OOM Testing Guide](../../docs/references/python-data-pipeline-oom-testing-guide.md)
- 선행 marker 정렬 작업: [github-290 plan](../github-290-align-primary-pytest-markers/01-plan-testing-primary-marker-selection.md)
- Issues: #303, #305, #306 (GitHub, read-only로 확인)
