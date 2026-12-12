# Rulesync

[작성 기준](../docs/development/ai-agent/README.md)에 따라 이 디렉터리의 원본을 변경한다. 대상은 [rulesync.jsonc](../rulesync.jsonc)에서 지정한다.

Git에는 원본과 설정, 잠금 파일만 포함한다. 새로 복제한 뒤 `mise run sync`를 실행하면 다음 파일이 로컬에 생성된다.

| 원본 | 로컬 생성물 |
| --- | --- |
| [rules/](rules/) | 루트·하위 `AGENTS.md`, `.agents/rules/`, `.github/copilot-instructions.md`, `.github/instructions/` |
| [skills/](skills/) | `.agents/skills/`, `.github/skills/` |

원본을 수정한 뒤에는 `mise exec -- rulesync generate`로 갱신하고 [검증과 삭제 절차](../docs/development/tooling/rulesync.md)를 따른다.
