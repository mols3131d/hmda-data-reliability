---
title: "Rulesync"
description: "Rulesync 기반 프로젝트 에이전트 자산의 복원, 생성, 검증 절차를 설명합니다."
categories:
  - ai-engineering
  - software-engineering
tags:
  - agent-skills
  - rulesync
  - tooling
---

# Rulesync

프로젝트 자산은 45.x 범위에서 mise가 잠근 Rulesync 버전으로 복원하고 생성한다. 공용 자산은 각 에이전트의 사용자 범위에서 읽는다. [AI Agent](../ai-agent/README.md)가 자산 관리 정책을 소유한다.

| Command | Purpose |
| --- | --- |
| `uv run --no-sync python scripts/rulesync.py install` | 잠금 상태로 외부 소스를 복원하고 생성 |
| `uv run --no-sync python scripts/rulesync.py update` | 선언된 외부 소스와 잠금 상태를 갱신하고 생성 |
| `uv run --no-sync python scripts/rulesync.py preview` | 변경 미리 보기 |
| `uv run --no-sync python scripts/rulesync.py validate` | 복원·생성, 추적 파일 변경 확인, doctor와 check |

소스와 타겟별 지원 기능은 [rulesync.jsonc](../../../rulesync.jsonc)가 소유한다. Langfuse 스킬은 고정 커밋에서 복원하며, Rulesync는 외부 스킬의 `allowed-tools`를 투영하지 않는다.

`.agents/skills/`는 OpenSpec 생성물과 공유한다. 삭제된 소스의 생성물을 정리할 때는 파일별 소유권을 확인한다. 일반 개발 세션에는 [Bootstrap](bootstrap.md)의 `mise run sync`를 사용한다.
