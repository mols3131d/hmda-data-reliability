---
type: openspec-spec-driven-tdd-spec
category: spec
title: reliability-schema-recovery
description: 관측 연도 별칭과 테이블 전체 복구 범위를 구분한다.
---

## ADDED Requirements

### Requirement: Table recovery year alias semantics

테이블 복구에서 `activity_year` 별칭을 사용해도 승인된 관측 파티션은 `source_year`로 식별해야 한다(SHALL).

#### Scenario: Distinct observation and activity years

- **WHEN** 대상 또는 복구 후보에서 두 연도가 다른 행을 포함한 테이블을 검증할 때
- **THEN** 관측 프로필은 승인된 원천 연도를 기준으로 삼고, 전체 테이블을 대상으로 하는 후보 검증과 복원 범위는 축소하지 않는다.
