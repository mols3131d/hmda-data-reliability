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

## Guides

| Guide | Repository-specific responsibility |
| --- | --- |
| [Bootstrap](bootstrap.md) | clone 이후 setup, session 준비와 intentional external tooling update entrypoint |
| [OpenSpec](openspec.md) | 이 repository의 OpenSpec integration과 project configuration 경로 |
| [Rulesync](rulesync.md) | Rulesync 소스 복원과 자산 생성 |
| [Lefthook](lefthook.md) | Git hook 설치, current behavior와 pre-commit/pre-push 운영 baseline |
| [Formatting](formatting.md) | Ruff, rumdl, Biome, Tombi의 repository-owned fix/check 경로와 configuration |
| [Tach](tach.md) | Python dependency boundary의 repository-specific ownership, coverage와 검증 경계 |

## Repository Surfaces

| Concern | Surface | Role |
| --- | --- | --- |
| setup / session / tooling update | [`scripts/bootstrap.py`](../../../scripts/bootstrap.py) | repository bootstrap workflow owner |
| OpenSpec project configuration | [`openspec/config.yaml`](../../../openspec/config.yaml) | repository-specific schema와 context/rule owner |
| Rulesync project projection | [`rulesync.jsonc`](../../../rulesync.jsonc) | HMDA 전용 자산의 생성 대상 |
| Agent Asset operation | [`scripts/rulesync.py`](../../../scripts/rulesync.py) | 프로젝트 자산 복원, 갱신 및 생성 |
| Git hooks | [`lefthook.yml`](../../../lefthook.yml) | hook behavior owner |
| Python formatter/linter | [`pyproject.toml`](../../../pyproject.toml) | Ruff configuration owner |
| Markdown formatter/linter | [`.rumdl.toml`](../../../.rumdl.toml) | rumdl configuration owner |
| repository-local Biome / Tombi execution | [`scripts/biome.py`](../../../scripts/biome.py), [`scripts/tombi.py`](../../../scripts/tombi.py) | local Node tool wrapper |
| docs index projection | [`scripts/generate_docs_indexes.py`](../../../scripts/generate_docs_indexes.py) | `docs/**/INDEX.tsv` generator; generated index는 직접 편집하지 않음 |
