---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Approved Backfill and Profile Scope
description: 승인한 테이블의 교체, 거부 사유와 연도별 관측 범위를 검증한다.
tasks_completed: 4
tasks_total: 4
---

## Tasks

- [x] 인용이 필요한 테이블의 후보를 승인된 파티션에 적용한다.
  - **Test first:** `raw.hmda-loans`의 후보 내보내기 오류를 승인 백필 호출로 재현한다.
  - **Done when:** 교체된 내용이 승인 후보와 같고 같은 요청을 반복하면 `already_recovered`로 검증만 재개한다.
- [x] 승인 게이트가 판정한 사유를 호출자에게 전달한다.
  - **Test first:** 기존 문구로 잡힌 예외에서 사유가 누락되는 것을 확인한다.
  - **Done when:** 승인, 후보, 교체 직전 경합, 대상 이탈, 관측 모집단 오류의 사유와 쓰기 차단을 검증한다. 내용·지연 복구의 이탈 사유가 같고 기존 메시지 기반 평가도 통과한다.
- [x] 파티션과 테이블 복구에서 연도 별칭의 의미를 회귀 테스트로 고정한다.
  - **Done when:** 두 연도가 다른 대상과 후보로 파일 단위 교체와 원천 연도 전체 프로필, 테이블 전체 복원과 관측 연도 프로필을 각각 구분하고 재실행 결과를 확인한다.
- [x] 도메인 안내에 복구 시 호출 방향과 승인 범위를 반영한다.
  - **Done when:** 개요의 실선이 복구 실행기에서 적재기로 향하고 복구 안내에서 관측 연도와 사유를 확인할 수 있다.
