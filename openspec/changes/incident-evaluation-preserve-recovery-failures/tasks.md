---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Preserve Recovery Failure Evidence
description: 행 수 감소의 파일 격리와 복구 후 근거 보존, 거부 사유별 분류를 검증한다.
tasks_completed: 2
tasks_total: 3
---

## Tasks

- [x] 행 수 감소 평가에서 대상과 작업 DB의 충돌을 차단한다.
  - **Test first** 대상이 기준 또는 후보 파일의 별칭일 때 쓰기 전에 거부되지 않는 사례를 재현한다.
  - **Done when** 두 작업 경로에 대해 기존 내용과 미생성 파일 상태가 보존되고 별도 대상과 작업 공간의 재사용이 성공한다.

- [x] 복구와 재실행이 끝난 뒤 검증 실패를 평가 결과로 반환한다.
  - **Test first** 생애주기 오류와 대상 검증의 `ValueError`가 복구 결과를 잃는 사례를 재현한다.
  - **Done when** 생애주기 실패와 대상 검증의 `DataOperationError`·`ValueError`에서 두 실행 결과와 변경 사실, `after_partition_mutation`, `resume_verification`, 오류 원인과 현재 산출물 또는 관측 실패 근거가 확인된다.

- [ ] 내용·지연 복구에서 구조화된 사유와 변경 상태로 실패를 분류한다.
  - **Test first** 같은 거부 사유에서 문구만 바꾸면 사례나 후속 조치가 달라지는 오류를 재현한다.
  - **Done when** 사유별 사례와 조치가 문구에 무관하고 최초 실행과 재실행의 변경 단계, 기존 공개 경로 및 보고서 회귀 검사가 통과한다.
