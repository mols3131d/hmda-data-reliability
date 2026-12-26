---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: First Partition Load Retry Tasks
description: 첫 적재 거부 후 재시도와 기존 파티션 및 후보 출처 정보의 보존을 검증한다.
tasks_completed: 2
tasks_total: 2
---

## Tasks

- [x] 첫 파티션 적재가 거부되면 대상 초기화를 롤백하고 정상 원천으로 재시도할 수 있게 한다.
  - **Test first:** 새 DuckDB에서 필수 컬럼 누락, 행 파싱 실패, 빈 파티션으로 적재가 거부된 직후 카탈로그를 조회하고 같은 대상에 정상 원천을 적재한다.
  - **Done when:** 각 실패 후 대상 테이블이 없고 재시도하면 요청한 파티션의 행만 한 번 저장되며 반환값이 실제 행 수와 일치한다.

- [x] 파티션 교체와 승인 후보 적재의 기존 보호 조건을 회귀 테스트로 확인한다.
  - **Done when:** 검증 실패, 예상 상태 불일치, 삽입 실패 후 기존 행과 출처 정보가 그대로이며 사용자 지정 스키마에 유효한 후보를 처음 적재할 때도 승인된 출처와 시각이 보존된다.
