---
type: openspec-spec-driven-tdd-spec
category: spec
title: hmda-data-ingestion
description: 첫 파티션 적재가 거부된 뒤 같은 대상에 재시도할 때의 상태를 명시한다.
---

## ADDED Requirements

### Requirement: Retry after rejected initial partition load

첫 파티션 적재에서 원천 검증에 실패하면 대상 테이블은 존재하지 않아야 한다(SHALL).

#### Scenario: Invalid source followed by a corrected source

- **GIVEN** 대상 테이블이 없는 데이터베이스에서
- **WHEN** 필수 컬럼 누락, 행 파싱 실패 또는 요청 파티션에 속하는 행이 없어 적재가 거부될 때
- **THEN** 실패 직후 대상 테이블이 없어야 한다.
- **AND** 같은 데이터베이스와 테이블명으로 유효한 원천을 적재하면 해당 파티션의 행만 한 번 적재되고 실제 행 수가 반환되어야 한다.
