# Rulesync

[작성 기준](../docs/development/ai-agent/README.md)에 따라 이 디렉터리의 원본을 변경한다. 대상은 [rulesync.jsonc](../rulesync.jsonc)에서 지정한다.

| 원본 | Git에 포함하는 생성물 | 로컬 생성물 |
| --- | --- | --- |
| [rules/](rules/) | 루트·하위 `AGENTS.md`, `.github/copilot-instructions.md`, `.github/instructions/` | `.agents/rules/` |
| [skills/](skills/) | 없음 | `.agents/skills/`, `.github/skills/` |
| [hooks.jsonc](hooks.jsonc) | `.github/hooks/copilot-hooks.json` | 없음 |

`mise exec -- rulesync generate`로 생성하고 [검증과 삭제 절차](../docs/development/tooling/rulesync.md)를 따른다.
