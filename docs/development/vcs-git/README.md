---
title: "Version Control and GitHub"
description: "Branch, commit, Pull Request와 review guide를 연결하는 docs/development/vcs-git directory의 entrypoint입니다."
categories:
  - software-engineering
tags:
  - git
  - github
---

# Version Control and GitHub

Git과 GitHub 작업의 진입점이다. 작업에 해당하는 문서를 읽고, 각 문서가 연결하는 규칙과 template을 따른다.

## Documents

| Task | Guide |
| --- | --- |
| Issue 작성·인계 댓글 | [GitHub Templates](../../../.github/templates/README.md), [Handoff Comment Template](../../../.github/templates/issue-handoff-comment.md) |
| branch 생성·운영 | [Branches](branch.md) |
| commit 작성 | [Commits](commit.md) |
| Pull Request 작성·갱신 | [Pull Requests](pull-request.md) |
| Pull Request review | [Pull Request Reviews](pull-request-review.md) |

## Ownership and Visibility

- 작업 상태·우선순위·일정은 저장소에 연결된 비공개 개인 GitHub Project에서만 관리한다. 공개 본문·댓글·라벨에 보드 정보나 내부 메모를 복제하지 않는다.
- 이슈 종류는 GitHub 타입으로 지정한다. 이슈와 PR을 함께 찾는 작업 성격과 영향 영역은 [라벨 기준](../../../.github/templates/README.md#labels)을 따른다.

## Boundary

이 문서는 탐색만 소유한다. 세부 규칙은 각 guide가 소유하고, 실제 작성 형식은 해당 guide가 연결하는 template이 소유한다.
