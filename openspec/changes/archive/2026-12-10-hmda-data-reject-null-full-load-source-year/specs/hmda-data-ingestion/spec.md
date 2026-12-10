---
type: openspec-spec-driven-tdd-spec
category: spec
title: hmda-data-ingestion
description: 전체 적재에서 파일명 기반 연도 provenance의 유효성과 원천 연도 보존을 정의한다.
---

## MODIFIED Requirements

### Requirement: Bronze load with provenance

시스템은 유효한 원천 행을 `raw.hmda_loans`에 적재하고 `source_file`, `source_file_name`, `source_year`, `ingested_at` provenance를 함께 보존해야 한다(SHALL). 전체 적재는 target 교체 후 `source_year`가 NULL인 행을 발견하면 HMDA data validation failure로 종료해야 한다(SHALL). 원천 `activity_year`와 파일명에서 추출한 `source_year`는 값이 달라도 각각 보존해야 한다(SHALL).

#### Scenario: Full source load

- **WHEN** 유효한 source set을 전체 적재할 때
- **THEN** Bronze dataset에는 원천 행과 provenance가 함께 저장되어야 한다.
- **AND** 같은 입력을 다시 전체 적재해도 행이 누적되어서는 안 된다.

#### Scenario: Full load with missing source year

- **GIVEN** 기존 Bronze target이 있을 때
- **WHEN** 파일명에서 연도를 추출할 수 없는 원천의 행을 전체 적재할 때
- **THEN** 전체 적재는 HMDA data validation failure로 종료해야 한다.
- **AND** target에는 교체된 행이 남을 수 있다.

#### Scenario: Full load with distinct activity and source years

- **WHEN** 나머지 적재 요건을 충족하는 원천에서 `activity_year`와 파일명에서 추출한 `source_year`가 서로 다를 때
- **THEN** 전체 적재는 성공하고 Bronze 행에는 두 값이 각각 보존되어야 한다.
