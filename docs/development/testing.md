---
title: "Testing Guide"
description: "Local pytest 실행 범위, marker, Git hook, PR CI와 추가 test evidence 수집 방법을 설명합니다."
categories:
  - software-engineering
tags:
  - ci
  - github-actions
  - lefthook
  - opentelemetry
  - pytest
  - testing
  - uv
---

# Testing Guide

로컬 runtime을 사용할 수 있는 사람과 agent가 pytest를 선택·실행하고 결과를 해석할 때 사용한다. Git hook과 PR CI가 어떤 검사를 실행하는지도 안내한다. 로컬 runtime을 사용할 수 없는 기여자에게 아래 명령은 필수 절차가 아니며, 병합에 필요한 repository-side 검증은 [Continuous Integration](ci/README.md)을 따른다.

테스트 시나리오와 oracle을 설계할 때는 [Test Design](test-design.md)을, `tests/` 파일을 수정하는 agent는 [테스트 작업 지침](../../.rulesync/rules/tests.md)을 참고한다.

## Start Here

실패 원인으로 테스트를 찾으려면 [장애별 코드와 회귀 테스트](../domains/OVERVIEW.md#goal-based-reading-paths)에서 시작한다. 변경과 직접 관련된 가장 좁은 범위부터 실행한다. 통과하면 관련 package suite로 넓히고, shared fixture·import·설정을 바꿨거나 영향 범위가 불확실할 때 전체 suite를 실행한다.

| Context          | Command                                                                   |
| ---------------- | ------------------------------------------------------------------------- |
| 한 test          | `uv run pytest tests/data_platform/test_sql.py::test_name`                |
| test module      | `uv run pytest tests/data_platform/test_sql.py`                           |
| domain directory | `uv run pytest tests/data_platform`                                       |
| 현재 suite 전체  | `uv run pytest`                                                           |
| 이름으로 선택    | `uv run pytest -k "keyword"`                                              |
| marker로 선택    | `uv run pytest -m "unit and not memory and not stress and not benchmark"` |

실패하면 먼저 원인을 조사한 뒤 같은 범위에서 다시 확인한다.

## Default Behavior

`pyproject.toml`의 pytest `addopts`는 모든 일반 실행에 필요한 correctness와 safety 기본값만 제공한다.

| Default                                            | Meaning                                                     |
| -------------------------------------------------- | ----------------------------------------------------------- |
| `--timeout=60`                                     | test 하나가 60초를 넘기면 실패시킨다.                       |
| `--strict-markers`                                 | 등록되지 않은 marker를 오류로 처리한다.                     |
| `-m 'not memory and not stress and not benchmark'` | 비용이 큰 resource/benchmark test를 기본 실행에서 제외한다. |

병렬 실행과 report 생성은 전역 기본값이 아니다. 넓은 suite에서 실행 시간을 줄일 때 `-n auto`를 명시하고, HTML report가 실제 evidence로 필요할 때만 `--html`을 사용한다.

## Git Hooks

Lefthook은 local Git hook을 실행할 수 있는 환경에서 빠른 feedback만 담당한다. Commit 전에는 staged file을 자동 수정하고, push 전에는 pushed Python의 정적 검사와 affected test, dbt test만 빠르게 확인한다. Hook을 사용할 수 없는 기여자에게 이를 병합 필수 검증의 유일한 실행 경로로 요구하지 않는다. `main` admission에서 CI가 소유하는 책임 경계는 [Admission Boundary](ci/admission.md)를 따른다.

| Hook         | Trigger                      | Action                                                                  |
| ------------ | ---------------------------- | ----------------------------------------------------------------------- |
| `pre-commit` | staged Markdown, JSON, JSONC | Biome으로 포맷하고 다시 스테이징                                        |
| `pre-commit` | staged Python                | changed file Ruff fix + format 후 자동 stage                            |
| `pre-push`   | pushed Python                | 존재하는 changed file Ruff check + format check, testmon affected tests |
| `pre-push`   | pushed dbt SQL/YAML          | `tests/dbt`                                                             |

`pre-commit`과 `pre-push`에는 project-wide type check나 full unit suite를 넣지 않는다. Python 전용 도구는 준비된 `.venv`에서 `uv run --no-sync`로 실행하고, 그 밖의 도구는 잠긴 mise 설치를 사용한다. 삭제된 file은 fixer와 linter 대상에서 제외한다.

Python push에서는 `--testmon --testmon-forceselect`로 local `.testmondata`가 알고 있는 실제 dependency를 기준으로 affected tests를 선택한다. `.testmondata`는 Git에서 제외된 local selection cache이며 validation evidence가 아니다. Cache가 없으면 첫 testmon 실행의 선택 이점이 작고, 실행하면서 dependency data가 생성·갱신된다.

Git에는 모든 `git pull`을 실행 전에 차단하는 `pre-pull` hook이 없다. Pull 안전성은 불완전한 local hook 조합을 추가하는 대신 merge 대상 branch가 CI를 통과한 clean state라는 invariant로 관리한다.

## Pull Request CI

이 section은 `CI Lite`의 현재 validation behavior를 설명한다. Merge admission policy와 validation responsibility는 [Continuous Integration](ci/README.md)의 책임별 계약이 소유한다.

`CI Lite`는 `main` 대상 Pull Request마다 시작한다. Workflow-level path filter 없이 변경 범위에 따라 내부 step을 선택하므로 required check 자체가 누락되지 않는다. 검증 대상은 PR head 단독이 아니라 현재 base와 합쳐진 prospective merge다.

### Change Routing

- 변경된 Markdown 중 현재 존재하는 파일을 Biome으로 포맷한다. `docs/**`에서는 포맷 적용 후 다시 검사한다.
- Python, `.python-version`, `pyproject.toml`, `uv.lock` 변경은 locked environment를 준비하고 changed Python file의 Ruff check + format check를 실행한다. 소스·의존성·일반 script와 영향이 불명확한 Python 변경은 project-wide `ty check`를 선택하고, CI 및 test directory 변경은 선택한 계약 범위와 changed Python file을 type-check한다.
- 명시적 `uv lock --check`는 `.python-version`, `pyproject.toml`, `uv.lock` 변경에 실행한다. Wheel 빌드는 해당 입력과 패키지 소스·리소스, root README·license 변경에 실행한다. 테스트나 CI script만 변경하면 두 검사를 선택하지 않으며 필요한 검증 환경의 `uv sync --locked`는 유지한다.
- JSON/JSONC와 TOML은 각각 Biome과 Tombi로 검증한다. 필요한 검증에 앞서 mise 잠금 파일에서 도구를 복원한다. mise 설정과 잠금 파일, OpenSpec 의존성 잠금 그래프가 바뀌면 전체 active OpenSpec strict 검증도 실행한다.
- CI 밖 repository Python script는 이름과 역할별 매핑 없이 전체 non-resource suite와 project-wide type 검사를 선택한다. 새 script나 rename된 entrypoint도 같은 기준을 사용한다.
- Canonical OpenSpec 변경은 capability별 테스트 매핑 없이 전체 non-resource suite와 project-wide type 검사를 선택한다. OpenSpec 구조 검증은 대상 Spec과 연결된 active Change를 선택하고, 유효한 신규 capability도 이름 등록 없이 같은 기준을 사용한다. Active Change와 archive만의 문서 변경은 기존 구조 검증 범위를 유지한다.
- CI workflow와 [`scripts/ci/`](../../scripts/ci/) helper, CI test 변경은 `tests/scripts/ci` 계약 suite를 선택한다. CI 파일이라는 이유만으로 Tach나 domain runtime suite를 선택하지 않으며 source·dependency 변경이 함께 있으면 해당 검증은 독립적으로 유지한다.
- 패키지 source·resource, dbt SQL/YAML, dependency state, root/shared test와 영향이 불명확한 Python 변경은 전체 non-resource suite를 선택한다. 수동 reverse-consumer 표를 관리하지 않는 대신 실행 범위가 넓어지는 정책이다.
- Python source, Tach configuration과 dependency state 변경은 [Tach](tooling/tach.md) runtime dependency check와 negative-path regression, source-level AST guard를 실행한다. Tach configuration 단독 변경도 locked environment를 준비한다. [경계 검사 목록](../../scripts/ci/boundaries.py)의 각 파일명은 `tests/` 아래 한 곳에서만 찾아야 한다. 세 검사 모두 `parents[2]`에서 저장소 루트를 찾으므로 `tests/<suite>/` 사이의 이동을 자동 반영한다. 깊이가 달라지면 잘못된 소스 검사에 앞서 중단한다. 파일명을 바꿀 때는 목록도 갱신한다. 누락·중복이면 실패한다. 경계 검사가 성공했을 때만 후속 pytest에서 같은 파일들을 제외한다.
- 전체 또는 선택 범위 모두 `unit`, `component`, `integration`을 유지하고 `memory`, `stress`, `benchmark`만 제외한다. Dependency 변경의 전체 suite에 dbt·Airflow runtime smoke도 포함되므로 별도 smoke 단계는 두지 않는다. 전체 검사와 범위 검사가 겹치면 전체 suite를 한 번 실행한다.
- 전체 suite 또는 선택된 target이 3개 이상이면 xdist를 사용한다.
- 일반 도메인의 현존하는 `test_*.py` 변경은 해당 최상위 테스트 디렉터리를 선택한다. 루트 테스트, Markdown을 포함한 공통 입력·fixture·지원 코드, 도메인 테스트 삭제·이름 변경, 경계 검사 이동은 전체 일반 테스트와 프로젝트 전체 타입 검사로 넓힌다. CI 전용 지원 코드와 테스트는 `tests/scripts/ci` 계약 범위를 유지한다. 상위 경로와 하위 경로가 모두 선택되면 pytest에는 상위 경로만 전달한다.
- Lefthook 설정 변경은 `lefthook validate`로 configuration을 확인한다.
- Python dependency setup은 Python/test/dependency boundary validation이 필요할 때만 수행하고 uv cache를 재사용한다.

### Markdown Handling

CI는 [Markdown 검사 기준](ci/markdown-validation.md)에 따라 포맷 차이를 로그와 단계 요약에 남긴다. 로컬에서 아래 Markdown 검사를 실행하면 작업 파일이 바뀔 수 있다.

CI는 formatting 결과를 branch에 write-back하지 않으며 별도의 post-merge Markdown autofix workflow도 두지 않는다. 로컬 runtime이 없는 기여자도 출력된 diff를 수정 근거로 사용할 수 있다.

### Local CI Steps

변경 경로 분류와 step 분기는 [`scripts/ci/`](../../scripts/ci/)에서 표준 라이브러리만 사용하는 Python script로 실행한다. [`classify_changes.py`](../../scripts/ci/classify_changes.py)는 선택 상태를 명시적으로 관리하고 [`classify_openspec.py`](../../scripts/ci/classify_openspec.py)에 전달한다. [`changed_files.py`](../../scripts/ci/changed_files.py)는 Git의 NUL 구분 출력을 사용해 파일 수집과 실패 전파를 담당한다. 두 helper는 직접 실행하지 않는다. 검사 실행은 [`run_checks.py`](../../scripts/ci/run_checks.py)의 `markdown`, `python`, `openspec`, `boundaries`, `pytest`, `json`, `toml`, `zizmor` 중 하나를 지정한다. Actions setup과 step 조건은 workflow에 유지한다. CI는 uv가 관리하는 Python interpreter를 분류 전에 준비하며 프로젝트 의존성은 선택된 검증에 필요한 경우에만 설치한다. Local 실행도 필요한 도구와 locked 환경을 준비한 뒤 repository root에서 호출한다.

```bash
set -o pipefail
git -c core.quotePath=false diff --no-renames --name-only <base> <head> | python3 scripts/ci/classify_changes.py --stdin
python3 scripts/ci/run_checks.py markdown
FULL_TYPE=false TYPE_TARGETS="src/hmda_reliability/reliability_ai tests/reliability_ai" python3 scripts/ci/run_checks.py python
BULK=false SPEC_TARGETS="reliability-agentic-review" python3 scripts/ci/run_checks.py openspec
FULL_TESTS=false TARGETS="tests/scripts/ci" python3 scripts/ci/run_checks.py pytest
uv run --no-sync python scripts/ci/run_checks.py json
```

파일을 수집하는 검사는 CI prospective merge의 `HEAD^1`과 `HEAD`를 비교하며 외부 revision 인자를 받지 않는다. 일반 local branch에서는 마지막 commit 변경만 비교하므로 전체 PR 검증으로 해석하지 않는다. 임의 범위의 분류는 위 `--stdin` 명령으로 확인하고, 해당 파일·도메인 검증은 도구나 pytest를 직접 호출한다. Git 비교 실패와 필수 도구 실패는 nonzero이며, Markdown 포맷 차이만으로는 실패하지 않는다.

`pytest` 검사를 명시적으로 호출할 때는 `FULL_TESTS=true` 또는 하나 이상의 `TARGETS`가 필요하다. 전체 검사가 아니면서 대상이 비어 있거나 ASCII 공백·tab·newline만 있으면 외부 도구를 실행하지 않고 exit 1로 실패한다. CI의 tests=false 선택은 pytest step 자체를 호출하지 않는다.

`pytest` 검사의 `BOUNDARIES_CHECKED` 기본값은 false다. CI는 앞선 boundary step의 성공 여부를 전달하며, local에서 true로 지정하려면 같은 revision의 전체 boundary 검사가 먼저 성공했어야 한다.

## Select Tests

### Markers

`unit`, `component`, `integration`은 test가 연결하는 경계를 나타내는 primary level marker다. 비용 측정을 포함해 각 테스트에 요구사항을 입증하는 가장 낮은 유효 경계 하나를 선택한다. 대표 시스템 사례는 책임을 소유한 디렉터리의 `test_system_*.py`와 `integration`으로 식별한다. 별도 시스템 마커를 추가하면 주 마커와 선택 조건을 이중으로 관리해야 한다. 벤치마크 디렉터리에서도 입력과 결과의 정확성 검사는 일반 실행에 남기고 비용 측정에만 `benchmark`를 붙인다.

| Marker        | Usage                                                                 |
| ------------- | --------------------------------------------------------------------- |
| `unit`        | real I/O나 다른 component 연결 없이 isolated behavior를 검증할 때     |
| `component`   | 하나의 component를 real local I/O 또는 tool boundary와 함께 검증할 때 |
| `integration` | 둘 이상의 project component 또는 system을 연결한 behavior를 검증할 때 |

`memory`, `stress`, `benchmark`는 test level을 대체하지 않는 opt-in 실행/resource marker다. 해당 contract를 검증하는 test의 primary level marker와 함께 사용할 수 있다.

| Marker      | Usage                                                        |
| ----------- | ------------------------------------------------------------ |
| `memory`    | 대표 input에서 process memory-budget contract를 검증할 때    |
| `stress`    | 의도적으로 고비용인 worst-case resource behavior를 검증할 때 |
| `benchmark` | `pytest-benchmark` 기반 opt-in 성능 측정을 실행할 때         |

```bash
uv run pytest -m "unit and not memory and not stress and not benchmark"
uv run pytest -m "integration and not memory and not stress and not benchmark"
uv run pytest -m memory
uv run pytest -m stress
uv run pytest -m benchmark -n 0
uv run pytest -m "not integration and not memory and not stress and not benchmark"
```

CLI의 `-m`은 `addopts`의 기본 marker 식 전체를 대체한다. 일반 정확성 검사에서 `-m`을 지정할 때는 `not memory and not stress and not benchmark`를 같은 식에 포함한다. Timing 측정 시에는 `xdist`를 끄고(`-n 0`) `--benchmark-disable`을 사용하지 않는다.

### W0 Data Lake Benchmarks

W0는 고정 seed 17로 생성한 2025년 HMDA 합성 Parquet 50,000행을 사용한다. 같은 호스트에서 LLM 추론과 다른 고부하 작업이 없는 시점에 직렬로 측정한다.

```bash
uv run --locked pytest -m benchmark -n 0 tests/data_operations/benchmark --benchmark-disable
uv run --locked python -m tests.data_operations.benchmark.measure \
  "artifacts/benchmarks/$(git rev-parse --short HEAD)-$(date +%s)" --repeat 3
```

첫 명령은 시나리오마다 실제 API와 정답 검증을 한 번 실행하는 smoke 검사다. 두 번째 명령은 Linux에서 시나리오별로 새 pytest 프로세스를 3회씩 직렬 실행한다. 각 프로세스에서 워밍업 1회와 측정 5회를 수행한다. 시작 전 시스템 캐시를 비우지 않는다. 일부만 실행하려면 `--scenario quality-gate-blocked --scenario rejected-backfill`처럼 지정한다. 일반 검사와 CI에서는 성능 측정을 실행하지 않는다.

| Workload                       | 라운드 시작 상태                                                      | 측정 범위                                                                                           |
| ------------------------------ | --------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| 신규 적재 / 같은 파티션 교체   | 빈 DuckDB 경로 / 같은 W0 파티션을 적재한 DuckDB                       | `load_raw_data` 전체                                                                                |
| 파티션 프로파일                | 매번 새 DuckDB에 W0 적재 및 Bronze 검증 완료                          | 읽기 전용 연결 열기·닫기와 `create_profile_snapshot`                                                |
| 품질 게이트                    | 매번 새 DuckDB에 W0 적재 및 Bronze 검증 완료                          | 전체 Bronze 파티션을 검사하는 `evaluate_quality_gate` 정상 경로                                     |
| 품질 차단                      | 매번 새 DuckDB에 W0 적재·검증 후 모든 `loan_amount`를 NULL로 변경     | `evaluate_quality_gate` 호출부터 `QualityGateError` 포착까지                                        |
| dbt build                      | 매번 새 DuckDB에 W0 적재 및 Bronze 검증 완료                          | `run_dbt_build`의 lock, dbt 서브프로세스 기동·파싱·모델 실행·테스트, candidate artifact 생성과 검증 |
| 승인된 파티션 백필             | 매번 새 DuckDB에 첫 행의 `loan_amount`가 1,000 큰 합성 W0 변형을 적재 | `execute_approved_backfill`의 승인 확인, lock, 후보 스테이징, 파티션 교체와 프로파일 재검증         |
| 승인된 파티션 백필과 lock 대기 | 같은 초기 상태에서 별도 스레드가 대상 DB의 mutation lock을 보유       | 같은 백필 API 전체와 제어된 lock 대기                                                               |
| 백필 승인 거절                 | 매번 새 DuckDB에 같은 변형을 적재하고 원본 W0 후보와 거절 기록을 구성 | `execute_approved_backfill` 호출부터 `ApprovalGateError` 포착까지                                   |

Parquet 생성, DB 초기화, 실패 조건 준비, 결과 검증과 임시 파일 삭제는 시간 측정에서 제외한다. 프로파일과 품질 게이트는 고정 관측 시각을 사용하고 종료 시 Bronze 집계와 content identity를 확인한다. 프로파일 오라클은 임시 DB에 컬럼을 추가해 스키마 해시가 바뀌는지 확인한다. 정상 게이트 오라클은 별도의 미측정 호출에서 같은 임시 DB의 `loan_amount`를 NULL로 바꿔 `null_spike(loan_amount)` 차단도 확인한다.

dbt 프로젝트·프로필 사본과 로그는 테스트별 임시 디렉터리를 사용한다. 각 라운드에 새 candidate target을 만들며 partial parse와 current projection 승격은 끈다. 매 라운드 종료 시 모델과 dbt 테스트의 상태, candidate artifact 쌍, staging 집계와 mart 그룹별 지표를 검증한다. Mart 기대값은 W0 Parquet에서 Python으로 계산한다. 라운드별 DB와 candidate, 테스트별 프로젝트 사본과 로그는 측정 밖에서 삭제한다.

승인된 백필은 합성 승인과 원본 W0 Parquet을 사용한다. 별도로 적재하고 집계를 검증한 원본 W0 DB의 content identity를 기대값으로 삼는다. 라운드 준비에서 변형 W0 적재와 승인을 구성하고, 실행 후 새 읽기 전용 연결에서 identity와 전체 행 수를 확인한다. 반환 결과의 승인·사건 식별자, 복구 전후 identity와 교체 상태를 확인한다. 반환된 프로파일의 자산, 파티션, 관측 시각, 행 수와 `loan_amount`·`income`의 NULL 비율도 W0 기대값에 대조한다.

실패 경로는 해당 예외가 발생해야 하며 다른 예외나 정상 반환은 실패로 처리한다. 품질 차단은 2025년의 `null_spike(loan_amount)` 하나만 보고해야 한다. 변경 직후와 차단 후 모두 전체 50,000행에서 `loan_amount`는 전부 NULL이고 `income`에는 NULL이 없으며 파티션 identity가 같아야 한다. 백필 거절은 같은 승인 ID와 `status=rejected`를 확인하고 변형 W0의 집계·identity가 보존됐는지 검사한다. 두 경로 모두 실행 후 새 읽기 전용 연결을 사용한다.

세 백필 시나리오는 같은 Parquet 파일 쌍을 사용한다. Bronze identity는 원천 파일 경로를 포함하므로 임시 디렉터리 위치에 따라 달라진다. JSON에 기록된 Parquet SHA-256으로 실행 간 입력 파일을 비교할 수 있다.

Lock 대기에서는 OS가 비차단 lock 시도를 거부한 뒤 보유 스레드에 50 ms의 지연을 준다. JSON의 `controlled_hold_seconds`는 주입한 지연이다. `observed_lock_wait_seconds_by_round`는 경합 확인 시점부터 blocking lock 획득까지 측정한 값으로, 주입 지연과 스레드 스케줄링 및 lock 해제 비용을 포함한다. 전체 API 시간에도 이 대기가 포함된다.

**RSS와 반복 결과**

새 출력 디렉터리의 `<scenario>-<번호>.json`에는 라운드별 초 단위 원자료(`stats.data`), 처리량(`stats.ops`, 초당 API 실행 수), 환경과 입력 조건이 남는다. 성공한 프로세스별로 저장하므로 중단 후에도 완료된 결과는 보존된다. `extra_info`의 `worker_pid`로 실행을 구분한다.

- `worker_peak_rss_kib`는 Linux `getrusage(RUSAGE_SELF).ru_maxrss`다. pytest 시작부터 테스트 본문의 마지막 검증까지 인터프리터, import, 입력 생성, DB 준비, 워밍업, 검증과 정리 비용을 포함한다. 보고서 생성은 제외한다.
- `children_peak_rss_kib`는 같은 시점의 `RUSAGE_CHILDREN`이다. 종료를 기다린 자식 중 가장 큰 단일 프로세스의 최대 RSS로 dbt 실행과 다른 보조 프로세스가 포함될 수 있다. 두 값의 단위는 KiB다. 서로 다른 시점의 최대값이므로 합산하면 동시 메모리 사용량을 알 수 없다.

`summary.json`은 각 프로세스의 시간 중앙값과 두 RSS 각각에 대해 반복 간 중앙값·최솟값·최댓값·표본 표준편차(1회면 `null`)를 기록한다. 변경 전후 같은 호스트·의존성·입력·캐시 조건에서 순서를 번갈아 실행하고 리비전별 원자료와 부하 기록을 보존한다. 시나리오별 시간 또는 RSS의 변경 후 중앙값이 변경 전 반복 최댓값을 넘으면 순서를 뒤집어 재측정한다. 반복 범위가 겹치거나 호스트 부하가 달라지면 판정을 보류한다. 이 기준은 추가 조사에만 사용한다.

### Rerun And Debug

직전 실패만 다시 실행하려면 다음 command를 사용한다.

```bash
uv run pytest --lf
```

병렬 실행 중 실패를 조사할 때는 병렬 실행을 끄고 상세 output을 확인한다.

```bash
uv run pytest -n 0 -vv -s tests/data_platform/test_sql.py
```

이 command는 빠른 기본 실행이 아니라 조사용이다. 문제를 확인한 뒤에는 원래의 focused command로 다시 검증한다.

## Additional Evidence

HTML report, coverage와 trace는 필요한 evidence가 있을 때만 수집한다.

```bash
mkdir -p artifacts
uv run pytest -n auto \
  --html=artifacts/pytest.html \
  --self-contained-html
```

```bash
uv run pytest --cov=src/hmda_reliability
```

Test별 trace가 필요하면 `--trace-per-test`를 사용한다. OTLP collector로 export할 때는 endpoint와 export option을 함께 지정한다.

```bash
uv run pytest --trace-per-test tests/data_platform/test_sql.py

OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317 \
	uv run pytest --export-traces
```

`artifacts/pytest.html`과 같은 generated report는 local 실행 결과물이며 authored source가 아니다.

## HMDA EDA

HMDA EDA는 six-core descriptive evidence, YAML export, static chart와 controlled actual-source evidence를 검증한다. 작은 deterministic correctness suite부터 실행한다.

```bash
uv run pytest tests/hmda_data/eda/
```

실제 source의 portable JSON 및 Markdown evidence는 다음 command로 함께 생성한다.

```bash
uv run python scripts/run_actual_source.py
```

> [!WARNING]
> 이 observation은 성능 또는 OOM 안전성 보장이 아니다. source fingerprint, revision과 실행 시각이 일치하는지 확인한다.

## Reliability AI Evaluation

Reliability AI의 deterministic suite·실제 합성 실험·사람 평가는 [Evaluation](review-ai-evaluation.md)을 따른다. 기본 pytest는 fake transport·고정 native Prompt·실제 SDK의 메모리 exporter를 사용하며 서버·모델을 호출하지 않는다. SDK 4.15.6은 기본 의존성이다. 최초 등록은 `hmda_reliability.reliability_ai.evaluation.setup`, 반복 실행은 `hmda_reliability.reliability_ai.evaluation.experiment`에서 명시적으로 수행한다. Offline 통과·구조적 완료·SDK 반환·실제 원격 적재·사람 평가는 구별한다.

`tests/` 아래 `ai`, `*_ai`, `investigation` 디렉터리는 하위 경로까지 자동으로 보호한다. 그 밖의 경로에서 AI를 호출하는 복합 흐름에는 `@pytest.mark.offline_ai`를 붙인다. 모듈 전체에 적용할 때는 `pytestmark = pytest.mark.offline_ai`를 선언한다. 이 표시는 주 마커와 별개이며 fixture가 시작되기 전에 결정한다.

보호 대상에서 시작한 모듈 등 넓은 범위의 fixture는 다른 테스트에서 정리되더라도 해당 정리 작업에 차단을 적용한다. 이때 오류는 정리를 실행한 항목에 보고된다.

각 보호 대상의 setup·실행·teardown 중 CPython audit event로 감지한 socket 주소 조회와 IPv4·IPv6 소켓 연결을 차단한다. SDK가 연결 오류를 처리해도 시도가 있으면 pytest가 실패한다. Node ID, `-m`, xdist로 실행해도 같은 규칙이 적용된다. [AI 테스트의 네트워크 차단](../../tests/conftest.py)

`--export-traces`를 사용하면 pytest가 시작 시 새로 구성한 provider의 OTLP/HTTP 전송을 허용한다. 같은 실행에서 기존 provider와 AI 클라이언트에는 오프라인 차단을 적용한다.

이 문서는 일반 pytest 선택, CI behavior와 공통 test result 해석을 소유한다.

## Interpret Results

실행하지 않은 test는 통과했다고 기록하지 않는다. 실패가 나면 test 자체의 오류, production behavior 불일치, requirement의 빈틈, environment 문제, 현재 작업과 무관한 baseline failure를 구분한다. Test를 약화하거나 무조건 skip해 실패를 숨기지 않는다.

## Related Guides

- [Continuous Integration](ci/README.md): CI의 목적·원칙·패턴과 책임별 운영 계약
- [Test Design](test-design.md): requirement를 scenario와 oracle로 바꾸는 방법
- [테스트 작업 지침](../../.rulesync/rules/tests.md): `tests/` 파일을 수정할 때의 agent context
- [`pyproject.toml`](../../pyproject.toml): pytest correctness/safety defaults와 marker 등록
- [`lefthook.yml`](../../lefthook.yml): commit/push 실행 정책
