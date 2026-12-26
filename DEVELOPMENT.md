# DEVELOPMENT

이 문서는 repository-wide **개발 환경, active tool choice, package layout과 code convention**을 소유한다. Test와 Git/GitHub처럼 별도 workflow가 있는 영역의 상세 규칙은 `docs/development/**`의 owning guide가 소유한다.

## Related Guides

| Document                                                           | Description                                                              |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------ |
| [ARCHITECTURE](docs/ARCHITECTURE.md)                               | 시스템 경계, 실행 경계, domain ownership guidance                        |
| [Environment Variables](docs/development/environment-variables.md) | 로컬 `.env` 구성, 표기 규칙, 도메인별 환경변수 소유 경계와 확장 원칙     |
| [Tooling](docs/development/tooling/README.md)                      | repository 개발·검증·유지보수 도구의 project-specific usage와 entrypoint |
| [Testing Guide](docs/development/testing.md)                       | pytest 실행 command, marker, report, coverage, tracing                   |
| [Test Design](docs/development/test-design.md)                     | test design, observable contract, scenario, oracle, validation 기준      |
| [Reliability AI Prompts](docs/development/review-ai-prompts.md)    | Native Prompt 조합·조사 history·호출 예산·명시적 설정                    |
| [Version Control and GitHub](docs/development/vcs-git/README.md)   | branch, commit, Pull Request와 review workflow                           |

## Quick Commands

| Purpose                    | Command                                          |
| -------------------------- | ------------------------------------------------ |
| Docs index                 | `uv run python scripts/generate_docs_indexes.py` |
| Tach dependency check      | `uv run --no-sync tach check`                    |
| Repository setup           | `mise run setup`                                 |
| Restore locked environment | `mise run sync`                                  |
| Upgrade development tools  | `mise run upgrade`                               |
| Format maintained files    | `mise run format`                                |
| Lint                       | `mise run lint`                                  |
| Test                       | `mise run test`                                  |

태스크의 범위와 첫 설정 절차는 [Bootstrap](docs/development/tooling/bootstrap.md)을 따른다. 개별 도구의 실행 방법은 [Tooling](docs/development/tooling/README.md)에서 확인한다.

## Development Environment

| Field              | Tools                                                                                        |
| ------------------ | -------------------------------------------------------------------------------------------- |
| Runtime            | `Python>=3.13`, `Node.js`                                                                    |
| Tool managers      | `uv`로 Python과 Python 도구, `mise`로 나머지 개발 도구                                       |
| Repository tooling | `OpenSpec`, `Rulesync`, `Lefthook`, `Ruff`, `Biome`, `Tombi`, `Tach`, `zizmor`, `actionlint` |
| Data platform      | `DuckDB`, `dbt`                                                                              |
| Orchestration      | `Apache Airflow 3.3.0`                                                                       |
| Analysis           | `Polars`                                                                                     |

Python 타입 검사는 `ty`로 통일한다. `mise run lint`는 프로젝트 전체에 `ty check`를 실행한다. [CI](docs/development/testing.md)는 애플리케이션 소스나 의존성이 바뀌면 프로젝트 전체를 검사한다.

## Layer Tool Choices

| Layer           | Tools                    | Responsibility                                 |
| --------------- | ------------------------ | ---------------------------------------------- |
| Bronze          | `DuckDB`, `PyArrow`      | raw query와 full/partition ingestion           |
| Silver / Gold   | `dbt Core`, `dbt-duckdb` | staging, mart, test와 `manifest.json`          |
| Contracts       | `Pydantic`               | reliability structured models                  |
| Control quality | custom profiler/detector | profile snapshot과 detection rules             |
| Remediation     | 결정론적 Python 함수     | assessment 결과의 초안 계산과 승인된 별도 복구 |
| AI runtime      | `OpenAI` Python SDK      | OpenAI-compatible bounded provider invocation  |
| Orchestration   | `Apache Airflow`         | DAG dependency와 task/data-update evidence     |

PyIceberg, Spark, cloud warehouse, FastAPI 기반 통합 pipeline CLI, 외부 catalog와 approval UI는 현재 active toolchain에 포함하지 않는다. Langfuse SDK의 OpenTelemetry 관측은 AI invocation에 한정하며 별도 telemetry platform을 운영하지 않는다.

## Package And Directory Layout

- 애플리케이션 package root는 `src/hmda_reliability/`다.
- 새 패키지를 만들기 전에 [도메인별 책임](docs/domains/OVERVIEW.md#ownership-map)을 확인한다. 기존 도메인은 `data_operations`, `data_platform`, `hmda_data`, `incident_evaluation`, `orchestration`, `reliability`, `reliability_ai`, `runtime_ai`다.

| Directory  | Purpose                              |
| ---------- | ------------------------------------ |
| `src/`     | 애플리케이션 package                 |
| `tests/`   | domain별 test                        |
| `dbt/`     | model·macro·설정                     |
| `data/`    | DuckDB·원천 데이터·metadata          |
| `docs/`    | 프로젝트 문서                        |
| `scripts/` | bootstrap·maintenance·utility script |

## Code Conventions

- SRP는 실용적으로 적용한다. Helper 추출은 complexity나 duplication을 실제로 줄일 때만 한다.
- One-class-per-file은 주요 type이나 model에만 적용하고 speculative file splitting을 피한다.

## Git Convention

Git/GitHub workflow는 [`docs/development/vcs-git/`](docs/development/vcs-git/README.md)가 소유한다. Commit message의 실제 형식과 type은 [`.gitmessage`](.gitmessage)를 따른다.
