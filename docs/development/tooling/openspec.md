---
title: "OpenSpec"
description: "이 repository에서 OpenSpec을 실행·갱신하는 integration 방식과 project-specific owning source를 연결합니다."
categories:
  - software-engineering
tags:
  - openspec
  - tooling
---

# OpenSpec

OpenSpec의 일반 workflow, slash command와 CLI reference는 [OpenSpec 공식 문서](https://openspec.dev/docs/)를 따른다. 이 문서는 **HMDA Data Reliability repository의 integration과 owning source**만 설명한다.

## Repository Integration

- [`openspec/config.yaml`](../../../openspec/config.yaml)은 사용할 schema와 repository-specific context/rule을 소유하며 `spec-driven-tdd` schema를 선택한다.
- Project-local `spec-driven-tdd` workflow/schema contract는 [`openspec/schemas/spec-driven-tdd/`](../../../openspec/schemas/spec-driven-tdd/)가 소유한다.
- [mise.toml](../../../mise.toml)에서 OpenSpec CLI 버전을 관리한다. CI와 pre-push는 잠긴 버전으로 명세를 검증한다.
- 에이전트 자산은 [Rulesync](rulesync.md)로 생성한다. 환경 준비와 갱신에서 `openspec init`과 `openspec update`를 실행하면 별도 스킬이 설치되므로 두 명령은 사용하지 않는다.

새로운 OpenSpec command, option 또는 tool 자체의 동작이 필요하면 repository 문서에 복제하지 않고 [공식 CLI reference](https://openspec.dev/docs/cli)를 확인한다.

## Artifact Authority

OpenSpec artifact authority와 instruction ownership map은 [`openspec/README.md`](../../../openspec/README.md)가 설명한다. Repository-specific context/rule은 [`openspec/config.yaml`](../../../openspec/config.yaml), workflow/schema contract는 [`openspec/schemas/spec-driven-tdd/`](../../../openspec/schemas/spec-driven-tdd/)가 소유한다. 이 tooling guide는 canonical boundary, naming rule 또는 artifact 작성 규칙을 다시 정의하지 않는다.

Current capability를 판단하거나 OpenSpec artifact를 작성할 때는 tooling 문서가 아니라 해당 OpenSpec owning source를 따른다.

## Boundary

- OpenSpec 일반 사용법과 CLI semantics → 공식 문서
- repository의 schema, artifact authority와 작성 규칙 → [`openspec/`](../../../openspec/README.md)의 owning source
- OpenSpec integration refresh 시점 → [Bootstrap](bootstrap.md)
