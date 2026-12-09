# Rulesync

Repository Agent asset policy는 [`docs/development/ai-agent/README.md`](../docs/development/ai-agent/README.md)를 따른다.

## Projection Ownership

| Surface | Git | Role |
| --- | --- | --- |
| `.rulesync/rules`, `.rulesync/skills/prj-*`, 프로젝트 config | Track | HMDA 전용 자산과 생성 대상 |
| `.github/instructions` | Track | GitHub.com이 repository에서 직접 소비하는 projection |
| `.agents/rules`, `.agents/skills`, `.claude/**`, `.codex/**`, `.github/skills/**`, generated `CLAUDE.md` | Ignore | runtime projection이며 필요할 때 Rulesync로 재생성 |

공용 자산은 사용자 범위에서 읽는다. 프로젝트 외부 스킬은 [rulesync.jsonc](../rulesync.jsonc)의 고정 소스에서 복원한다.
