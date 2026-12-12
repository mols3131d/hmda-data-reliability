---
name: prj-vcs-git-github
description: >-
  Load repository guidance for GitHub issue triage, priority, effort, dates,
  dependencies, Projects and work history, as well as branch, staging, commit,
  PR and review operations. Use when live GitHub state affects a decision.
  Skip unrelated code inspection. This skill only selects guides and templates.
---

# Git and GitHub Context

Git과 GitHub 작업 전에 필요한 repository context만 로드한다. 세부 정책과 작성 형식은 아래 source가 소유하고, 이 Skill은 선택만 소유한다.

## Load

| Task | Read |
| --- | --- |
| 작업 종류가 아직 불명확함 | [`docs/development/vcs-git/README.md`](../../../docs/development/vcs-git/README.md) |
| Repository content 변경 준비 또는 Branch 작업 | [`branch.md`](../../../docs/development/vcs-git/branch.md) |
| Stage, commit, amend, rebase, reset, history rewrite | [`commit.md`](../../../docs/development/vcs-git/commit.md); commit message를 작성하면 [`.gitmessage`](../../../.gitmessage), branch 정책이 판단에 영향을 주면 [`branch.md`](../../../docs/development/vcs-git/branch.md)도 읽음 |
| 이슈 생성·분류·검색, 선행 관계, 우선순위·작업량·일정, Project 상태 | [GitHub Work Management](../../../docs/development/vcs-git/github-work-management.md) |
| 이슈 작성, 라벨, 이슈와 PR 연결, 인계 댓글 | [GitHub Templates](../../../.github/templates/README.md), 인계 시 [Handoff Comment](../../../.github/templates/issue-handoff-comment.md) |
| Pull Request 생성·갱신·상태·readiness·merge 판단 | [`pull-request.md`](../../../docs/development/vcs-git/pull-request.md); body를 작성하면 [Pull Request template](../../../.github/pull_request_template.md)도 읽음 |
| Pull Request review | [`pull-request-review.md`](../../../docs/development/vcs-git/pull-request-review.md); review body를 작성하면 [review template](../../../.github/templates/pull-request-review.md)도 읽음 |

## Live State

대상 이슈·Project, branch/head, PR, 검사·승인, 병합 가능 여부와 보호 규칙 중 판단에 영향을 주는 현재 상태만 확인한다. 대상이나 작업이 바뀌면 필요한 문서를 다시 선택한다.

## Boundary

Context loading은 mutation 권한을 부여하지 않는다. 실제 Git/GitHub action과 code review·testing 방법론은 해당 작업 capability가 소유한다.
