---
name: prj-vcs-git-github
description: >-
  Select HMDA guidance for Git changes, GitHub issues, Projects, PRs and reviews.
  Use before repository edits and for work history or live merge decisions.
  Skip code inspection unrelated to Git or GitHub.
---

# Git and GitHub Context

현재 작업에 해당하는 행만 선택한다. 가이드는 `docs/development/vcs-git/`, 양식은 `.github/` 기준이다. 작성 양식은 본문을 쓸 때만 연다.

| 작업 | 필요한 자료 |
| --- | --- |
| 이슈 분류·의존성, 우선순위, 작업량, 일정과 보드 상태 | 가이드 `github-work-management.md` |
| 이슈 작성, 라벨, 과거 작업 검색, 이슈와 PR 연결 | `.github/templates/README.md`의 해당 절과 필요한 양식 |
| 결정·차단 사유·재개 조건 인계 | `templates/issue-handoff-comment.md` |
| 저장소 변경 준비, 브랜치 생성·재사용 | 가이드 `branch.md` |
| 스테이징, 커밋, 이력 수정 | 가이드 `commit.md`, 메시지는 저장소 루트의 `.gitmessage` |
| PR 생성·갱신, 리뷰 준비 판정, 병합 | 가이드 `pull-request.md`, 양식 `pull_request_template.md` |
| PR 변경분 검토와 의견 작성 | 가이드 `pull-request-review.md`, 양식 `templates/pull-request-review.md` |

## Live State

- 실제 상태를 묻거나 변경할 때는 해당 이슈·보드 항목 또는 브랜치·PR을 조회한다. 양식만 살피는 작업에는 원격 조회가 필요 없다.
- 공개 기록에 계획 정보를 인용할 때는 작업 관리 가이드의 공개 범위를 확인한다.
- 리뷰 준비나 병합 판단에는 현재 기준·대상 커밋, 검사, 리뷰, 충돌과 적용 규칙을 대조한다. 대상이나 근거가 바뀌면 다시 판단한다. 문서 선택과 준비 판정은 게시·승인·병합 권한을 부여하지 않는다.
