---
title: "Rulesync"
description: "Rulesync CLI로 프로젝트 지침·스킬·훅을 생성하고 검증하며 이전 설치를 정리합니다."
categories:
  - ai-engineering
  - software-engineering
tags:
  - agent-skills
  - rulesync
  - tooling
---

# Rulesync

[프로젝트 원본](../../../.rulesync/README.md)을 수정한 뒤 mise가 잠근 Rulesync를 실행한다. [환경 준비](bootstrap.md)의 `setup`, `sync`, `upgrade`도 같은 원본에서 생성한다.

```bash
mise exec -- rulesync generate --dry-run
mise exec -- rulesync generate
mise exec -- rulesync doctor --strict
mise exec -- rulesync generate --check
```

추적하는 생성물은 원본과 함께 커밋한다. CI는 빈 디렉터리에 다시 생성한 결과와 Git에 포함한 파일을 비교해 변경, 누락과 폐기된 사본을 검사한다. 명령 성공만으로 에이전트가 실제 세션에서 어떤 지침을 선택했는지 판단할 수 없다.

## Copilot Hooks

[훅 원본](../../../.rulesync/hooks.jsonc)은 네 이벤트마다 로거에 이름을 전달한다. [Copilot](https://docs.github.com/en/copilot/reference/hooks-reference)의 입력에는 이벤트 이름이 생략될 수 있다. [VS Code Local](https://code.visualstudio.com/docs/agents/reference/hooks-reference)의 입력에 이벤트 이름이 있으면 설정과 일치할 때만 처리한다. [로거](../../../scripts/log_agent_event.py)는 허용된 메타데이터만 기록한다.

## Removed Skills

원본을 삭제하거나 이름을 바꾼 뒤에는 이전 사본이 남아도 기본 검사가 통과할 수 있다. `.agents/skills`와 `.github/skills`에서 정리될 경로를 먼저 확인한다.

```bash
mise exec -- rulesync generate --targets agentsskills,copilot --features skills --delete --dry-run
```

`--delete`는 개인 스킬도 삭제할 수 있다. 삭제 목록이 모두 폐기한 프로젝트 사본일 때만 위 명령에서 `--dry-run`을 뺀다. 그 외에는 해당 사본만 골라 옮긴다. 수정본은 먼저 보관한다.

## Existing Checkouts

기존 설치에서 전환할 때는 다음 순서로 한 번 정리한다.

1. 이전 외부 스킬 캐시 `.rulesync/skills/.curated/langfuse`가 남아 있으면 생성 전에 프로젝트 밖으로 옮긴다. 캐시가 남으면 다시 배포될 수 있다.
1. 위 미리 보기에서 이전 개발·검토·조사 스킬과 `langfuse`, `openspec-*` 사본을 확인하고 정리한다. 이전 도구가 만든 `.claude/skills`, `.gemini/skills`, `.agents/workflows/opsx-*`, `.gemini/commands/opsx`도 사용했다면 소유자를 확인한다.
1. `mise run sync` 후 두 생성 경로의 프로젝트 스킬을 [현재 목록](../ai-agent/README.md#project-skills)과 대조한다. 사용자 전역 자산은 이 절차의 대상에서 제외한다.
