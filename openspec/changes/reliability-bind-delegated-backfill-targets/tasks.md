---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Delegated Backfill Execution
description: 표준 사건의 백필 실행과 대상 충돌 차단, 권한 없는 조사 결과를 검증한다.
tasks_completed: 3
tasks_total: 3
---

## Tasks

- [x] 결측 급증의 논리 자산과 승인 백필의 물리 대상을 구분해 대조한다.
  - **Test first:** 표준 `DataOperationRequest`로 프로필을 측정하고 탐지·초안 생성 후 승인 백필이 조사 전에 거절되는 오류와 대상 열을 제외해도 복구가 실행되는 오류를 재현한다.
  - **Done when:** 정상 요청은 실제 파티션 변경과 조사 대상 열의 결측률을 영수증에 남긴다. 사건·자산·테이블·파티션이 충돌하거나 명시한 프로필 열에서 조사 대상이 빠지면 조사와 변경을 시작하지 않는다.

- [x] 결측 급증 위임에서 테이블 스키마 복구 요청을 차단한다.
  - **Test first:** 사건 식별자가 일치하고 작업이 허용된 스키마 복구 요청이 조사를 시작하는 오류를 재현한다.
  - **Done when:** 단독·동시 요청 모두 조사와 실행 영수증 없이 `blocked`를 반환하고 독립적인 스키마 복구는 계속 동작한다.

- [x] 실행 권한이 없거나 조사가 미완료인 경우의 보고와 무변경을 보장한다.
  - **Done when:** 승인 요청이 없을 때 표준 초안은 제안 없는 `completed`, 승인 대기 백필 초안은 제안만 있는 `awaiting_approval`로 구분된다. 승인 거부와 조사 실패에서도 대상은 그대로이며 기존 `null-spike/v1` 기록을 오프라인으로 재생할 수 있다.
