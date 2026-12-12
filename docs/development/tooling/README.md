---
title: "Tooling"
description: "Repository 개발·검증·유지보수 workflow를 지원하는 도구의 project-specific usage, owning source와 managed state를 연결하는 entrypoint입니다."
categories:
  - software-engineering
tags:
  - bootstrap
  - lefthook
  - openspec
  - rulesync
  - tooling
---

# Tooling

이 directory는 **제품을 구성하는 기술 스택이 아니라 repository의 개발·검증·유지보수 workflow를 지원하는 도구**만 다룬다.

## Documentation Rule

- 일반 설치 방법, 전체 CLI reference, tool 자체의 기능과 일반 troubleshooting은 공식 문서에 맡긴다.
- 이 repository에서 선택한 wrapper, configuration, entrypoint, ownership boundary와 예외만 local guide에 기록한다.
- 자주 바뀌는 exact version과 tool 내부 command/glob은 owning source를 우선하고, 사람이 반복해서 알아야 하는 안정적인 의도만 문서에 요약한다.
- Lock과 generated output은 관리되는 state 또는 projection이지 정책 owner가 아니다. 직접 편집하지 않고 해당 repository workflow로 갱신한다.

## Boundary

`tooling`에는 OpenSpec, Rulesync, Lefthook, formatter/linter와 repository bootstrap처럼 개발 workflow를 보조하는 도구가 들어간다.

Application 또는 runtime을 구성하는 기술 스택은 이 directory의 소유 범위가 아니다. 예를 들어 DuckDB, dbt, Apache Airflow, LangGraph와 application SDK는 [`DEVELOPMENT.md`](../../../DEVELOPMENT.md), [`ARCHITECTURE.md`](../../ARCHITECTURE.md)와 domain guide의 owning boundary를 따른다.

## Version Policy

uv는 Python 버전, 가상 환경, Python 의존성과 Ruff·ty·pytest 같은 Python 전용 도구를 관리한다. mise는 Node와 나머지 개발 도구를 관리한다. 일반 개발과 CI는 잠금 파일을 사용한다. mise 레지스트리가 제공하는 도구는 레지스트리 이름으로 선언한다. 레지스트리에 없는 Rulesync와 OpenSpec은 npm 백엔드로 설치한다.

| Tracking | Tools                                                                                            | Update rule                                                                            |
| -------- | ------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------- |
| Latest   | Hypothesis, zizmor                                                                               | 갱신 시 최신 호환 안정 버전을 선택한다.                                                |
| LTS      | Node.js                                                                                          | `lts`로 최신 LTS 릴리스를 선택한다. 새 LTS 메이저는 잠금 갱신 시 반영한다.             |
| Major    | actionlint, Biome, Tombi, OpenSpec, Rulesync, pytest와 일반 pytest 플러그인, mypy, python-dotenv | 현재 메이저 안에서 갱신한다.                                                           |
| Minor    | Python, Lefthook, rumdl, Ruff, Tach, OpenTelemetry, pytest-opentelemetry, uv build backend       | 현재 마이너의 패치만 받는다. OpenTelemetry API·SDK와 pytest 추적 검증은 함께 확인한다. |
| Exact    | ty, CI의 uv·mise·GitHub Actions                                                                  | 갱신할 릴리스를 명시적으로 선택한다. GitHub Actions는 전체 커밋 SHA로 고정한다.        |

버전 범위는 [mise.toml](../../../mise.toml), [pyproject.toml](../../../pyproject.toml), [.python-version](../../../.python-version)과 [CI Lite](../../../.github/workflows/ci-lite.yml)에 선언한다. `mise run upgrade`로 mise 도구, Python 패치 릴리스와 uv 개발 그룹을 함께 갱신한다.

개별 도구는 `uv lock --upgrade-package <tool>` 또는 `mise lock --bump <tool>`로 갱신한다. `mise.lock`과 `.mise/locks/`의 npm 의존성 그래프를 함께 커밋한다. 일반 복원에는 `mise run sync`를 사용한다.

## Guides

| Guide                       | Repository-specific responsibility                                               |
| --------------------------- | -------------------------------------------------------------------------------- |
| [Bootstrap](bootstrap.md)   | clone 이후 setup, session 준비와 intentional external tooling update entrypoint  |
| [OpenSpec](openspec.md)     | 이 repository의 OpenSpec integration과 project configuration 경로                |
| [Rulesync](rulesync.md)     | 에이전트 자산 생성·검증과 이전 설치 정리                                         |
| [Lefthook](lefthook.md)     | Git hook 설치, current behavior와 pre-commit/pre-push 운영 baseline              |
| [Formatting](formatting.md) | Ruff, rumdl, Biome, Tombi의 repository-owned fix/check 경로와 configuration      |
| [Tach](tach.md)             | Python dependency boundary의 repository-specific ownership, coverage와 검증 경계 |

## Repository Surfaces

| Concern                                  | Surface                                                                                          | Role                                                                |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------- |
| setup, upgrade, sync, format, lint, test | [`mise.toml`](../../../mise.toml)                                                                | 개발 시작과 공통 검증 태스크                                        |
| Non-Python tools                         | [`mise.toml`](../../../mise.toml), [`mise.lock`](../../../mise.lock)                             | 도구 버전 요청과 잠긴 설치 상태                                     |
| OpenSpec project configuration           | [`openspec/config.yaml`](../../../openspec/config.yaml)                                          | repository-specific schema와 context/rule owner                     |
| Rulesync project projection              | [`rulesync.jsonc`](../../../rulesync.jsonc)                                                      | HMDA 전용 자산의 생성 대상                                          |
| Agent assets                             | [`.rulesync/`](../../../.rulesync/README.md)                                                     | 프로젝트 지침과 스킬의 원본                                         |
| Git hooks                                | [`lefthook.yml`](../../../lefthook.yml)                                                          | hook behavior owner                                                 |
| Python formatter/linter                  | [`pyproject.toml`](../../../pyproject.toml)                                                      | Ruff configuration owner                                            |
| Markdown formatter/linter                | [`.rumdl.toml`](../../../.rumdl.toml)                                                            | rumdl configuration owner                                           |
| repository-local Biome / Tombi execution | [`scripts/biome.py`](../../../scripts/biome.py), [`scripts/tombi.py`](../../../scripts/tombi.py) | 잠긴 mise 도구를 호출하는 wrapper                                   |
| docs index projection                    | [`scripts/generate_docs_indexes.py`](../../../scripts/generate_docs_indexes.py)                  | `docs/**/INDEX.tsv` generator; generated index는 직접 편집하지 않음 |
