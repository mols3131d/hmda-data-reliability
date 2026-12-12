---
title: "GitHub Work Management"
description: "이슈를 분류하고 우선순위·작업량·일정을 정할 때, Project의 진행 상태를 갱신하거나 관련 PR과 과거 결정을 찾을 때 사용합니다."
categories:
  - software-engineering
tags:
  - github
  - project-management
---

# GitHub Work Management

이슈에 **무엇을 해결할지** 기록하고, 저장소에 연결된 비공개 Project에서 **어떤 순서로 진행할지** 살핀다. 우선순위와 작업량은 이슈에 한 번 입력한다. 보드에서도 [같은 필드를 조회하고 편집](https://docs.github.com/en/issues/planning-and-tracking-with-projects/understanding-fields/about-issue-fields)할 수 있다.

## Where to Record Work

| 정보                   | 기록 위치                                   | 기준                                                                                                                                             |
| ---------------------- | ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| 문제, 범위, 완료 조건  | Issue 본문                                  | [목적별 양식](../../../.github/templates/README.md#issue-forms)을 고르고 제목에 검색할 기능명과 증상을 쓴다.                                     |
| 작업 종류와 주제       | Type, Labels                                | 종류는 `Bug`, `Feature`, `Task` 중 하나로 지정한다. 이슈와 PR을 함께 찾을 주제는 [라벨](../../../.github/templates/README.md#labels)로 연결한다. |
| 작업 분해와 선행 조건  | Sub-issues, Blocked by                      | 하위 작업과 실행 순서를 구분한다. 같은 상위 이슈에 속해도 병렬로 진행할 수 있다.                                                                 |
| 우선순위, 작업량, 일정 | Issue Fields                                | 이슈의 `Priority`, `Effort`, `Start date`, `Target date`를 사용한다.                                                                             |
| 진행 단계              | Project의 `Status`                          | 진행 상황이 달라지면 보드에서 갱신한다. 이슈의 열림·닫힘과 구분한다.                                                                             |
| 변경 이유와 검증 근거  | [Pull Request](pull-request.md#description) | 관련 이슈, 실제 확인한 결과와 남은 위험을 연결한다.                                                                                              |

장기 계약은 [OpenSpec](../../../openspec/specs/), 아키텍처와 정책은 [문서](../../)에 반영한다. 이슈와 PR에는 해당 결정을 뒷받침하는 근거와 링크를 남긴다.

## Triage

접수 후 Type과 Project 등록 여부를 확인한다. [이슈 필드](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/adding-and-managing-issue-fields)는 이슈 사이드바, Project 표 또는 API에서 지정한다. 이슈 양식의 입력란이나 본문 YAML로 값을 관리하지 않는다.

| Priority | 판단 기준                                                            |
| -------- | -------------------------------------------------------------------- |
| Urgent   | 데이터 손실, 잘못된 복구, 핵심 경로 마비 등 즉시 대응할 위험이 있다. |
| High     | 중요한 결함을 해결하거나 여러 작업의 선행 조건을 해소한다.           |
| Medium   | 계획된 일반 작업이다.                                                |
| Low      | 다른 작업을 막지 않으며 시기를 유연하게 정할 수 있다.                |

**Effort**는 구현과 검증을 합친 상대적 작업량이다. 국소 수정은 `Low`, 한 컴포넌트 안에서 통합 검증까지 필요하면 `Medium`, 여러 계약이나 복구 경로를 함께 검증하면 `High`로 본다. 예를 들어 작은 검증 오류가 전체 적재를 막으면 우선순위는 높고 작업량은 작을 수 있다.

- 시작일과 완료 목표일은 정해진 날짜만 입력한다. 미정인 값은 비워 둔다.
- PR에는 관련 이슈의 우선순위·작업량을 옮겨 적지 않는다. PR이나 Project의 임시 항목에서는 이슈 필드가 비어 있는 것이 정상이다.
- Project 열을 구성할 때 기존 이슈 필드를 선택한다. 같은 이름의 별도 Project 필드를 만들면 값이 분리된다. 연동을 확인할 때는 이슈와 표에서 같은 항목의 값이 일치하는지 대조한다.

## Progress and Handoff

1. 작업을 시작할 때 선행 이슈와 완료 조건을 확인하고 진행 단계를 갱신한다. 차단 원인은 이슈 관계로 표시한다.
1. PR을 열 때 [종료 대상과 부분 작업](../../../.github/templates/README.md#references)을 구분한다. 중요한 결정이나 재개 조건이 달라졌을 때만 [인계 댓글](../../../.github/templates/issue-handoff-comment.md)을 남긴다.
1. 병합 후에는 남은 완료 조건과 이슈 상태를 확인한다. 완료 단계로 옮길 때 이슈를 자동으로 닫는 워크플로가 적용되는지 먼저 확인한다.

## Search

저장소의 Issues에서 조건을 조합한다. 예를 들어 `is:issue is:open field.priority:high field.effort:medium`은 우선순위가 높고 작업량이 중간인 열린 이슈를 찾는다. 선행 작업을 기다리는 항목은 `is:blocked`로 좁힌다. [검색 예시](../../../.github/templates/README.md#find-work)에서 과거 결함, 하위 이슈와 관련 PR을 찾을 수 있다.

## Visibility

이 저장소에서는 계획 필드를 `Restricted`로 유지한다. 소유자와 읽기 권한이 있는 저장소 협업자가 값을 볼 수 있다. 비공개 Project의 접근 권한은 별도로 관리한다. [필드 정의와 공개 범위](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/managing-issue-fields)를 변경하면 같은 소유자의 다른 저장소에도 영향을 줄 수 있다.

공개 이슈·PR 본문, 댓글, 라벨, 커밋에는 개별 작업의 제한된 필드 값, 내부 일정과 보드 메모를 복제하지 않는다.
