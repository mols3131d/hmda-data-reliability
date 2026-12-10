---
type: plan
title: GitHub Work Management and Personal Project Plan
description: Issue #304의 작업 관리 체계 전환(Issue·PR·Project·OpenSpec·문서·Inbox 소유권, 라벨 대응표, 개인 Project 설계, 단계별 실행·검증 계획)을 정의한다.
tags:
  - domain:chore
  - github
  - project-management
  - workflow
---

# GitHub Work Management and Personal Project Plan

> [!NOTE]
> Issue [#304](https://github.com/mols3131d/hmda-data-reliability/issues/304)의 **준비·계획 단계(plan-only)** checkpoint다. 기준 commit은 `main` `bde331029413771883e7b4976f4122d4e0459942`, 작업 branch는 `agent/chore/plan-github-work-management`다. 이 단계에서는 live GitHub Project·라벨·Issue 변경이나 구현을 수행하지 않는다.

## Current Baseline

2026-12-10 기준 저장소와 GitHub live 상태(read-only 조회)를 확인한 결과는 다음과 같다.

### Repository and Templates

- **Base revision / branch:** `main` `bde331029413771883e7b4976f4122d4e0459942`, branch `agent/chore/plan-github-work-management`
- **Repository visibility:** `mols3131d/hmda-data-reliability` (`PUBLIC`, `hasProjectsEnabled: true`, personal owner `mols3131d`)
- **Issue template:** [`.github/ISSUE_TEMPLATE/issue.md`](../../.github/ISSUE_TEMPLATE/issue.md) 단일 Markdown template(`General Issue`: `Objective`, `Acceptance`, `Context`, 선택 `Evidence`/`Environment`/`Boundaries`/`Open Decisions`, 하단 YAML block)
- **PR and review templates:** [`.github/pull_request_template.md`](../../.github/pull_request_template.md) (`Summary`, `Goal`, `Tasks`, `Checklist`, `Boundaries`), [`.github/templates/pull-request-review.md`](../../.github/templates/pull-request-review.md), [`.github/templates/README.md`](../../.github/templates/README.md)
- **Pending template PR conflict:** Open Draft PR [#297](https://github.com/mols3131d/hmda-data-reliability/pull/297)(`agent/docs/relocate-issue-metadata-frontmatter`)이 `.github/ISSUE_TEMPLATE/issue.md`의 frontmatter 제거와 `.github/templates/README.md` 개정을 보류 중으로 갖고 있다.

### Live Labels and Historical Usage

저장소에는 11개 라벨이 존재하며, 최근 Issue·PR에서는 사실상 사용되지 않고 있다.

| Label | Color | Description | Historical Usage (298 PRs / Issues) |
| --- | --- | --- | --- |
| `bug` | `d73a4a` | Something isn't working | PR 2건 (`#5` 등), Issue 0건 |
| `documentation` | `0075ca` | Improvements or additions to documentation | PR 62건, Issue 0건 |
| `enhancement` | `a2eeef` | New feature or request | PR 19건, Issue 0건 |
| `docs` | `ededed` | (empty) | PR 3건 (`#107` 등), Issue 0건 |
| `nonexistent` | `ededed` | (empty) | 0건 |
| `duplicate` | `cfd3d7` | This issue or pull request already exists | 0건 |
| `good first issue` | `7057ff` | Good for newcomers | 0건 |
| `help wanted` | `008672` | Extra attention is needed | 0건 |
| `invalid` | `e4e669` | This doesn't seem right | 0건 |
| `question` | `d876e3` | Further information is requested | 0건 |
| `wontfix` | `ffffff` | This will not be worked on | 0건 |

- PR 라벨 사용은 2026-08-05~2026-08-16(PR `#4`~`#111`)의 82건에만 한정되며, PR `#112`~`#308`과 현재 open Issue 9건(`#283`, `#293`, `#294`, `#295`, `#302`, `#303`, `#304`, `#305`, `#306`) 및 최근 closed Issue 50건에는 라벨과 Project item 연결이 모두 0건이다.
- GitHub Issue Type은 현재 open Issue에서 미사용(`issueType: null`) 상태다.

### Personal GitHub Projects

- 확인된 기존 개인 Project는 각각 다른 저장소 전용이며, 공유 개인 보드 후보를 확인하지 못했다.
- 따라서 `hmda-data-reliability`와 타 저장소 Issue, 개인 Draft item을 함께 관리하는 기존 공용 개인 Project는 존재하지 않는다.

### Active Inbox and Open Workstreams

- **`main`의 `inbox/`:** `inbox/github-262..290`에 대응하는 PR `#262`~`#290`은 모두 `MERGED` 상태다. 시간 기반 작업물인 `inbox/2026-10-02/`(4건: Review AI 실패/Langfuse 조사 3건, CI script 분리 조사 1건)와 `inbox/2026-10-23/`(MVP acceptance 감사 보고 1건)이 남아 있다.
- **Open Draft PRs (미병합 branch 소유):** `#291`(`agent/feat/build-ingestion-agent-harness`), `#297`(`agent/docs/relocate-issue-metadata-frontmatter`), `#298`(`agent/docs/prepare-skill-context-review`), `#299`(`agent/chore/rebuild-agent-assets-safely`).
- **Open Issues:** `#283`, `#293`, `#294`, `#295`, `#302`, `#303`, `#304`, `#305`, `#306`. 이 중 `#303`, `#304`, `#306`은 본문에 `<!-- hmda-preparation-checkpoint -->`를 사용 중이며, `#283`, `#293`~`#295`, `#302`, `#305`에는 아직 없다.
- **관련 지침 소유권:** [`AGENTS.md`](../../AGENTS.md), [`inbox/AGENTS.md`](../AGENTS.md), [`inbox/_guidelines/durable-artifacts.md`](../_guidelines/durable-artifacts.md), [`inbox/_guidelines/handoff.md`](../_guidelines/handoff.md), [`openspec/README.md`](../../openspec/README.md), [`openspec/config.yaml`](../../openspec/config.yaml), [`docs/development/vcs-git/README.md`](../../docs/development/vcs-git/README.md), [`.rulesync/skills/prj-vcs-git-github/SKILL.md`](../../.rulesync/skills/prj-vcs-git-github/SKILL.md), [`docs/development/ai-agent/README.md`](../../docs/development/ai-agent/README.md).

## Verified vs Proposed Decisions

### Verified Facts

- **GitHub Project v2 View GraphQL API 지원 범위:** 2026-12-10 live `gh api graphql` 스키마 introspection(`Mutation`, `CreateProjectV2ViewInput`, `UpdateProjectV2ViewInput`, `ProjectV2ViewConfigurationInput`, `ProjectV2ViewLayout`)으로 `createProjectV2View`, `updateProjectV2View`, `deleteProjectV2View` mutation의 존재를 확인했다. `CreateProjectV2ViewInput`은 `projectId`, `name`, `layout`(`BOARD_LAYOUT`·`TABLE_LAYOUT`·`ROADMAP_LAYOUT`), `configuration`을, `UpdateProjectV2ViewInput`은 `viewId`, `name`, `layout`, `filter`, `configuration`을 포함한다. `ProjectV2ViewConfigurationInput`은 현재 `visibleFieldIds`만 노출하며 grouping·sorting 입력 필드는 제공하지 않는다. 따라서 View 생성·이름·layout·filter·표시 필드는 GraphQL로 단계화해 새 보드에서 runtime 검증하고, grouping·sorting은 API 입력 부재 시 Web UI에서 확인·적용한다. (재현 조회: `gh api graphql -f query='{ cfg: __type(name: "ProjectV2ViewConfigurationInput") { inputFields { name } } layout: __type(name: "ProjectV2ViewLayout") { enumValues { name } } }'` 및 `Mutation`·`CreateProjectV2ViewInput`·`UpdateProjectV2ViewInput` 조회)
- **기존 개인 Project 분리 상태:** 확인된 기존 개인 Project는 각각 다른 저장소 전용이며, 공유 개인 보드 후보를 확인하지 못했다.
- **공개/비공개 경계:** `hmda-data-reliability` 저장소는 `PUBLIC`이고 개인 Project는 `PRIVATE`로 운영한다. 따라서 비공개 Project의 내부 메모, 개인 일정, 우선순위 큐, 미공개 Draft 내용을 공개 Issue·PR·commit·`inbox/`에 복제해서는 안 된다.

### Proposed Authority and Ownership

| Surface | Owns | Does Not Own |
| --- | --- | --- |
| GitHub Issue | 공개 작업의 목적(`Objective`), 범위·경계(`Boundaries`), 수용 기준(`Acceptance`), 공개 결정·근거, 이슈 간 의존성(`Blocked by`/`Blocking`) 및 sub-issue 관계 | 비공개 일정·우선순위 큐, 시스템 정본 spec/docs, PR diff 검증 결과 |
| GitHub PR | Branch 변경의 diff, 검토·자동화 검증(`Checklist`, `Review Readiness`), `main` 통합 승인 경계 | 작업 큐 우선순위, 장기 요구사항·정본 아키텍처 계약 |
| Personal Project (Private) | 저장소 횡단 작업 큐, 비공개 Draft item, `Status`, `Priority`, `Area`, `Target date`, 내부 인계 메모(Draft 본문/전용 text field) | 공개 저장소의 승인·머지 권한, 시스템 정본 계약 |
| OpenSpec (`openspec/`) | `specs/`의 current capability 정본 계약과 `changes/`의 구조적 변경 proposal·delta·tasks | 일반 작업 큐·우선순위 관리, 비-spec 단순 운영/문서 작업 |
| Canonical Docs (`docs/`, `AGENTS.md`, `DEVELOPMENT.md`) | 시스템 아키텍처, 도메인 경계, 개발·VCS·테스트·문서·에이전트 운영 정책 정본 | 진행 중 작업 목록과 세션별 임시 상태 |
| `inbox/` | 세션 간 checkpoint, 다중 관점 리뷰 bundle, 깊은 기술 조사처럼 git-backed 근거가 필요한 비정본 작업물 | 전체 작업 목록·상태·우선순위 정본(기존 이력은 삭제하지 않고 유지) |

### Proposed State and Priority Ownership

- **`Status` 단일 소유자:** 개인 Project `Status` 필드만 사용한다(`Inbox` / `Ready` / `In progress` / `Waiting` / `Done`). `status:*` 라벨이나 Issue 본문 내 상태 배지는 만들지 않는다.
- **`Priority` 단일 소유자:** 개인 Project `Priority` 필드만 사용한다(`P0` / `P1` / `P2`). `priority:*` 라벨이나 본문 우선순위 필드는 두지 않는다.
- **GitHub 네이티브 상태와의 분리:** Issue `OPEN`/`CLOSED` 및 PR `Draft`/`Ready`/`MERGED`는 GitHub 네이티브가 소유한다. 단순 Issue close나 PR merge 시 자동으로 Project `Done`으로 바꾸는 규칙은 검증 완료 의미를 보존하기 위해 자동화하지 않는다.

### Proposed Label Mapping Without Live Deletion

현재 라벨 11개를 즉시 삭제하지 않고, 성격 분류 용도로 최소화해 대응표를 먼저 확정한 뒤 단계적으로 정리한다.

| Existing Label | Proposed Action | Target Mapping / Role | Migration Scope |
| --- | --- | --- | --- |
| `bug` | 유지 | 버그 보고·수정 (`[Bug]` 또는 `fix:` 작업) | 기존 PR 2건 유지 |
| `enhancement` | 유지 | 기능 추가·개선 (`feat:` / `perf:` 작업) | 기존 PR 19건 유지 |
| `documentation` | 유지 | 문서·템플릿·가이드 변경 (`docs:` 작업) | 기존 PR 62건 유지 |
| `docs` | 통합 후 폐기 후보 | `documentation`으로 통합 | 과거 PR 3건(`#107` 등)에 `documentation` 부여 후 `docs` 삭제 여부 결정 필요 |
| `nonexistent` | 삭제 후보 | 용도 없음(사용 0건, 빈 설명) | 영향 PR/Issue 0건 확인 후 삭제 승인 필요 |
| `duplicate`, `invalid`, `wontfix`, `question` | 유지(종료·보류 보조) | Issue 종료 사유 및 추가 질의 표시 | 사용 0건이나 GitHub 표준 분류로 보존 |
| `good first issue`, `help wanted` | 유지 또는 폐기 결정 필요 | 외부 기여자용 표준 라벨 | 개인 중심 저장소에서 비활성 상태 유지 시 삭제 여부 결정 필요 |

- 신규 라벨(`chore`, `research` 등)은 초기부터 남발하지 않고, Issue title prefix와 템플릿 구분만으로 부족할 때 최소 범위로만 추가한다.

### Proposed Personal Project Design (Default Minimal Proposal)

- **기본안(Create New Private Board):** 확인된 기존 개인 Project가 각각 다른 저장소 전용이므로, `hmda-data-reliability`와 타 개인 저장소 Issue 및 개인 Draft item을 통합 관리하는 **새 Private 개인 Project**를 생성한다.
- **최소 필드 구성(선택 필드 제외):**
  - Built-in 활용: `Title`, `Assignees`, `Labels`, `Linked pull requests`, `Repository`, `Parent issue`, `Sub-issues progress`
  - Custom fields(4종만 유지, `Size`/`Iteration` 등 선택 필드는 추가하지 않음):
    - `Status` (Single select): `Inbox`, `Ready`, `In progress`, `Waiting`, `Done`
    - `Priority` (Single select): `P0`, `P1`, `P2`
    - `Area` (Single select): `hmda` 및 타 저장소·개인 업무 영역을 구분하는 최소 선택값(Issue가 없는 Draft 분류 포함)
    - `Target date` (Date): 합의된 마감·목표일(없으면 공란)
- **보기 구성 (`createProjectV2View`/`updateProjectV2View` + UI grouping/sorting 보완):**
  - GraphQL(`name`, `layout`, `filter`, `visibleFieldIds`)로 1차 구성 후 새 Private 보드에서 runtime 검증하고, API 입력이 없는 grouping·sorting은 Web UI에서 적용한다.
  - `수집함` (`TABLE_LAYOUT` 또는 `BOARD_LAYOUT`): `Status`가 `Inbox` 또는 미설정인 신규·미분류 item filter
  - `이번 주` (`TABLE_LAYOUT`): `Status`가 `Ready`/`In progress`이거나 `Target date`가 도래한 작업 filter (`Priority` 정렬은 UI 확인·적용)
  - `진행 중` (`BOARD_LAYOUT`): `Status`가 `In progress` 또는 `Waiting`인 작업 filter
  - `대기` (`TABLE_LAYOUT`): `Status`가 `Waiting`이거나 차단된 항목 filter
  - `프로젝트별` (`TABLE_LAYOUT`): `Repository` 또는 `Area` 기준 그룹화(UI 확인·적용)

## Implementation Increments and Acceptance

### Increment 1: Authority Contract and Decision Lock

- **작업:** Issue·PR·Project·OpenSpec·정본 문서·`inbox/` 소유권과 `Status`/`Priority` 단일 소유자, 신규 개인 Project 생성 기본안, 라벨 대응표를 확정한다.
- **산출물:** 정본 문서 반영 대상 목록 확정(실제 반영은 Increment 6에서 수행) 및 미결정 사항 기록.
- **Acceptance:**
  - 각 surface의 중복 소유 항목(상태·우선순위·요구사항)이 0건이다.
  - 공개/비공개 정보 경계 위반 경로가 식별·차단된다.

### Increment 2: Personal Multi-Repo Project Setup

- **작업:** `gh`/GraphQL로 새 Private 개인 Project와 최소 custom fields(`Status`, `Priority`, `Area`, `Target date`), Project README를 구성하고, `createProjectV2View`·`updateProjectV2View`로 5개 View(`수집함`, `이번 주`, `진행 중`, `대기`, `프로젝트별`)의 생성·이름·layout·filter·`visibleFieldIds`를 단계 적용해 새 보드에서 runtime 검증한다. API 입력이 없는 grouping·sorting은 Web UI에서 확인·적용한다.
- **Acceptance:**
  - `hmda-data-reliability` Issue(예: `#304`)와 타 저장소 Issue 또는 개인 Draft item이 하나의 Project에서 함께 조회된다.
  - 5개 View가 `createProjectV2View`/`updateProjectV2View`로 생성·갱신되고, filter·표시 필드 및 UI grouping·sorting이 의도대로 동작한다.
  - Project README가 `Status`/`Priority` 정의 및 비공개 경계를 명시한다.

### Increment 3: Label Cleanup and Consolidation

- **작업:** 확정된 라벨 대응표와 후속 사용자 결정에 따라 과거 PR 3건의 `docs` → `documentation` 재부착 및 `docs`·`nonexistent` 등 승인된 정리 대상 라벨을 처리하고, 현재 open Issue(`#283`, `#293`~`#295`, `#302`~`#306`)에 합의된 최소 라벨만 부여한다.
- **Acceptance:**
  - 승인된 범위 내에서 중복·불필요 라벨이 정리된다.
  - 상태·우선순위 라벨이 0개다.

### Increment 4: Issue, PR, and Handoff Templates Overhaul

- **작업:**
  - `.github/ISSUE_TEMPLATE/`를 목적별 템플릿 3종(작업/개선, 버그, 조사/설계)으로 개편하고 `.github/templates/README.md`를 갱신한다(단일 Markdown 유지 대신 GitHub native 선택을 지원하는 형식을 기본으로 검토).
  - [`.github/pull_request_template.md`](../../.github/pull_request_template.md)에 Issue 연결(`Closes #` / `Refs #`)과 비공개 Project 정보 비복제 안내를 보완한다.
  - Issue/PR 인계 댓글 표준 형식(예: `.github/templates/issue-handoff-comment.md` 또는 `.github/templates/README.md` 내 표준 스니펫)을 정의한다.
  - Open PR [#297](https://github.com/mols3131d/hmda-data-reliability/pull/297)의 변경 방향(frontmatter 제거 vs 신규 템플릿 개편)과 충돌하지 않도록 선후 관계 또는 통합을 조율한다.
- **Acceptance:**
  - `New Issue` 진입 시 작업/개선·버그·조사/설계 3종이 의도대로 구분된다.
  - Markdown lint(`rumdl`)와 `scripts/ci/run_checks.py markdown`을 통과한다.

### Increment 5: Active Inbox and Open Decisions Migration

- **작업:** 과거 `inbox/` 일괄 삭제·복사 없이, 현재 진행 중 작업과 미해결 결정만 기존/신규 Issue 및 개인 Project에 연결한다.
  - Open Issues `#283`, `#293`~`#295`, `#302`~`#306`을 개인 Project에 등록하고 `Status`·`Priority`·`Area` 및 `#306` tracking과의 의존성(`Blocked by`/`Sub-issues`)을 연결한다.
  - `inbox/2026-10-02/`(Review AI 실패 조사·CI 분리 조사)와 `inbox/2026-10-23/`(MVP acceptance 감사)의 미해결 항목 중 아직 유효한 항목은 `#302` 등 관련 Issue에 링크·요약 이관하고, 완료/구버전 항목은 비정본 기록으로 그대로 둔다.
  - Open Draft PR `#291`, `#297`, `#298`, `#299`의 연결 Issue 유무를 확인해 Project에 반영한다.
- **Acceptance:**
  - 현재 활성 작업·미해결 결정이 모두 GitHub Issue + Project item으로 추적 가능하다.
  - 정본 계약(`docs/**`, `openspec/specs/**`) 내용이 GitHub Issue 본문에 무단 복제되지 않았다.

### Increment 6: Agent Guidance Update and One-Issue End-to-End Pilot

- **작업:**
  - 에이전트 작업 조회·상태 갱신·결정 기록·인계 지침을 새 체계로 갱신한다: [`AGENTS.md`](../../AGENTS.md), [`inbox/AGENTS.md`](../AGENTS.md), [`inbox/_guidelines/durable-artifacts.md`](../_guidelines/durable-artifacts.md), [`inbox/_guidelines/handoff.md`](../_guidelines/handoff.md), [`docs/development/vcs-git/README.md`](../../docs/development/vcs-git/README.md), [`docs/development/vcs-git/pull-request.md`](../../docs/development/vcs-git/pull-request.md), [`.rulesync/skills/prj-vcs-git-github/SKILL.md`](../../.rulesync/skills/prj-vcs-git-github/SKILL.md) (Rulesync projection 검증 포함: `uv run --no-sync python scripts/rulesync.py validate`).
  - **1건 End-to-End Pilot 실행:** `#306` tracking 스트림(`#293`~`#295`, `#305`, `#283`)의 작업 순서를 재정렬하지 않도록 **`#304` 관련 소규모 후속 작업 Issue 1건**을 권장 기본 Pilot으로 삼아 `Inbox 접수 → Project Ready/Priority 분류 → In progress 착수 → PR 생성·Issue 연결 → 인계/리뷰 댓글 → CI·검증 통과 → Merge·Issue Close → Project Done` 전 경로를 검증한다.
- **Acceptance:**
  - Pilot Issue가 접수부터 완료(`Done`/`Closed`)까지 새 템플릿·라벨·Project 필드·인계 댓글 규칙만으로 완주되고, 상태/우선순위의 이중 관리나 `inbox/` 남용이 발생하지 않는다.
  - Pilot 검증 근거가 `#304` 및 해당 Pilot Issue/PR에 기록되고, `rumdl`/`rulesync` 등 적용 가능한 자동화 검증이 통과한다.

## Cross-Stream Dependencies

- **PR [#297](https://github.com/mols3131d/hmda-data-reliability/pull/297) (`agent/docs/relocate-issue-metadata-frontmatter`, Draft):** `.github/ISSUE_TEMPLATE/issue.md`와 `.github/templates/README.md`를 수정 중이다. Increment 4 착수 전에 병합·종료·흡수 여부를 결정해야 한다.
- **PR [#298](https://github.com/mols3131d/hmda-data-reliability/pull/298), [#299](https://github.com/mols3131d/hmda-data-reliability/pull/299) (Draft):** Skill context 최적화와 agent asset 도구 정비를 다룬다. Increment 6에서 `.rulesync/skills/` 또는 Rulesync 출력을 수정할 때 충돌 여부를 재확인한다.
- **Issues `#302`, `#303`, `#305`, `#306`:** 현재 `<!-- hmda-preparation-checkpoint -->`와 `inbox/`를 병행해 준비·실행 중인 병렬 스트림이다. Increment 4~6 적용 전까지 기존 준비 흐름을 깨뜨리지 않고, `#306` 우선순위를 흔들지 않는 범위에서 Increment 5에 편입한다.

## Explicit Later Decisions

일상적 구성 선택(새 Private 개인 보드 신설, 선택 필드 미도입, `Status` 5옵션, `#304` 관련 소규모 후속 작업 1건 Pilot)은 위 기본 제안대로 진행한다. 구현 단계(Increment 3·4) 실행 전 사용자의 명시적 결정이 필요한 항목은 다음 2건이다.

1. **과거·미사용 라벨 삭제 여부 (Increment 3):** 과거 PR 3건의 `docs`를 `documentation`으로 재매핑한 뒤 `docs`를 삭제할지, 그리고 `nonexistent`(0건) 및 미사용 기본 라벨(`good first issue`, `help wanted`)을 실제로 삭제할지 보존할지 결정한다.
1. **PR [#297](https://github.com/mols3131d/hmda-data-reliability/pull/297) 처리 방향 (Increment 4):** `.github/ISSUE_TEMPLATE/issue.md`와 `.github/templates/README.md`를 변경 중인 open Draft PR `#297`을 먼저 반영·종료할지, `#304`의 3종 템플릿 개편에서 통합·대체할지 결정한다.

## Resume Point and Blockers

### Resume Point

- **Branch / Base:** `agent/chore/plan-github-work-management` (origin에 push된 최신 commit SHA 확인)
- **Plan artifact:** `inbox/github-304-github-work-management/00-plan-github-work-management.md`
- **First command on resume:**

```bash
git fetch origin && git status -sb && gh issue view 304 --json body,labels,projectItems && gh pr view 297 --json state,headRefOid
```

- **First step on resume:** Lead의 구현 승인과 위 2건의 명시적 결정(라벨 삭제 범위, PR `#297` 처리)을 확인한 뒤 Increment 1 확정 → Increment 2(새 Private 개인 Project 생성, 필드 및 GraphQL `createProjectV2View`/`updateProjectV2View` 적용·검증, UI grouping/sorting 보완) 순서로 진행한다.

### Actual Blockers

- **View grouping/sorting API 미노출(부분 제약):** View 생성·이름·layout·filter·`visibleFieldIds`는 GraphQL로 자동화할 수 있지만, `ProjectV2ViewConfigurationInput`에 grouping·sorting 입력이 없으므로 해당 두 속성만 Increment 2에서 Web UI 확인·적용이 필요하다.
- **준비 단계 범위 경계:** Issue `#304`의 현재 위임 범위는 계획 수립까지이며, Lead의 구현 승인 및 위 명시적 결정 확정 전에는 live Project·라벨·Issue·템플릿 변경을 진행하지 않는다.
