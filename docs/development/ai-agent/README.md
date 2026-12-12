---
title: "AI Agent"
description: "프로젝트 지침과 스킬을 어디에서 수정하고 언제 적용할지 정합니다."
categories:
  - ai-engineering
  - software-engineering
tags:
  - rulesync
---

# AI Agent

## Asset Management

프로젝트 전용 지침과 스킬은 [Rulesync 원본](../../../.rulesync/README.md)에서 관리한다. 공용 자산은 각 개발자의 사용자 범위에 둔다. 대상 도구는 [프로젝트 설정](../../../rulesync.jsonc)에서 선택한다.

| 적용 조건          | 원본                                                 | 작성 기준                                                                                                  |
| ------------------ | ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 저장소 전체        | [프로젝트 규칙](../../../.rulesync/rules/project.md) | 모든 작업에 필요한 판단 기준과 문서 진입점만 둔다.                                                         |
| 디렉터리·파일 유형 | [경로별 규칙](../../../.rulesync/rules/)             | 상위 지침과 달라지는 행동만 쓴다. 하위 `AGENTS.md`는 `globs`와 `agentsmd.subprojectPath: auto`로 생성한다. |
| 작업 목적          | [스킬](../../../.rulesync/skills/)                   | 이름과 설명으로 필요한 스킬만 선택한다. 상세 정책과 명세는 담당 문서에 연결한다.                           |

## Project Skills

- [prj-spec-driven-tdd-rpi](../../../.rulesync/skills/prj-spec-driven-tdd-rpi/SKILL.md)는 기존 OpenSpec 변경에 따른 구현과 검토 후 수정에 사용한다.
- [prj-testing-context](../../../.rulesync/skills/prj-testing-context/SKILL.md)는 테스트 설계, 파일 수정, 실행과 설정 확인에 필요한 문서를 선택한다.
- [prj-vcs-git-github](../../../.rulesync/skills/prj-vcs-git-github/SKILL.md)는 브랜치·커밋, 이슈·프로젝트, PR·검토에서 필요한 지침을 선택한다.

자산을 수정하면 [생성과 검증](../tooling/rulesync.md) 절차를 따른다. 설계 결정과 검증 기록은 해당 이슈와 PR에 남긴다.
