---
title: "AI Agent"
description: "Repository의 agent instruction surface 선택과 Rule/Skill/Subagent asset management guidance를 모으는 docs/development/ai-agent directory의 entrypoint입니다."
categories:
  - ai-engineering
  - software-engineering
tags:
  - rulesync
---

# AI Agent

이 directory는 repository에서 **instruction surface 선택과 agent asset 관리 정책**을 소유한다. 세부 Rule/Skill 작성법은 각 문서가 소유한다.

## Surface Selection

| Applicability | Surface |
| --- | --- |
| repository 전체 | root `/AGENTS.md` |
| 하나의 directory subtree | nearest `AGENTS.md` |
| path, glob, file type, extension 같은 구조적 scope | [Rule](rule.md) |
| task intent와 semantic relevance | [Skill](skill.md) |
| 독립 실행 context로 분리할 전문 역할 | 에이전트 런타임의 사용자 범위 Subagent |

Rule과 Skill은 내용이 아니라 **적용 방식**으로 구분한다. Skill도 정책, 제약, 판단 기준 같은 instruction을 담을 수 있다. Subagent는 별도 실행 context가 specialization, isolation, capability 또는 independence 이점을 줄 때만 사용한다.

같은 지침을 여러 surface에 복제하지 않는다. 하나의 subtree가 자연스럽게 소유할 수 있으면 `AGENTS.md`를 사용하고, cross-cutting structural scope는 Rule, task-selected context는 Skill을 사용한다.

## Asset Management

AI agent asset 관리는 **Rulesync-first**다.

| Asset | Management |
| --- | --- |
| 프로젝트 Rule 또는 Skill | Rulesync |
| 여러 저장소에서 공통으로 쓰는 Rule·Skill·Subagent | 개발자의 글로벌 Rulesync 설정 |

프로젝트 Rulesync는 `.rulesync/`의 HMDA 전용 자산을 생성한다. 공용 자산은 각 에이전트가 사용자 범위에서 발견한다. 프로젝트에 필요한 외부 스킬도 Rulesync 소스로 고정한다.

Rulesync projection은 원본 자산에서 생성된다.

Asset 복원·갱신, Rulesync projection 검증과 외부 Skill 복원은 [Rulesync tooling guide](../tooling/rulesync.md)의 repository entrypoint를 사용한다.

## Boundary

이 문서는 **surface 선택과 asset management policy**만 소유한다. Rule-specific 기준은 [Rule](rule.md), Skill-specific 기준은 [Skill](skill.md)이 소유한다. Rulesync의 자산 생성과 복원은 [Rulesync tooling guide](../tooling/rulesync.md), Subagent의 target별 discovery·delegation·permission semantics는 해당 runtime의 owning source를 따른다.
