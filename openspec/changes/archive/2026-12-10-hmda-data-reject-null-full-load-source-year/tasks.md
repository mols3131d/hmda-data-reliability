---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Full Load Source Year Tasks
description: 교체 후 연도 provenance 검증과 회귀 테스트를 구현한다.
tasks_completed: 1
tasks_total: 1
---

## Tasks

- [x] 전체 적재에서 NULL `source_year`를 검증한다.
  - **Test first:** 정상 원천과 연도 없는 파일을 함께 적재하면 기존 loader에서는 오류가 발생하지 않음을 확인한다.
  - **Done when:** 회귀 테스트에서 연도 없는 파일의 교체 후 검증 오류와 저장된 교체 행을 확인하고, 유효한 연도 및 서로 다른 두 연도의 성공 적재를 확인한다.
