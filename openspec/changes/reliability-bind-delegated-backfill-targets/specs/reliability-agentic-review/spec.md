---
type: openspec-spec-driven-tdd-spec
category: spec
title: reliability-agentic-review
description: 결측 급증의 대상 검증과 위임 결과를 외부 승인 및 실제 초안에 연결한다.
---

## ADDED Requirements

### Requirement: Delegated null spike target binding

결측 급증 조사는 사건과 프로필의 논리 자산, 승인된 제안과 요청 및 프로필의 물리 테이블을 각 식별 체계 안에서 검증해야 한다(SHALL).

#### Scenario: Standard operation identifiers

- **GIVEN** 실제 탐지와 초안 생성으로 얻은 사건의 자산은 `source.hmda_reliability.raw.hmda_loans`이고 대상 테이블은 `raw.hmda_loans`일 때
- **WHEN** 해당 사건과 파티션에 유효한 외부 승인과 실행 권한이 있고 조사가 완료되면
- **THEN** 백필을 실행하고 실제 변경 및 조사 대상 열의 결측률을 포함한 재검증 결과를 영수증에 보존해야 한다.
- **AND** 프로필의 열 목록이 비어 있으면 전체 열을 측정하는 기존 동작을 유지한다.

#### Scenario: Conflicting recovery scope

- **WHEN** 사건, 자산, 테이블 또는 파티션이 조사 대상과 다르거나, 명시한 프로필 열 목록에서 조사 대상 열이 빠졌거나, 결측 급증에 테이블 스키마 복구를 요청할 때
- **THEN** 조사와 데이터 변경 전에 요청을 차단해야 한다.

### Requirement: Investigation without recovery authority

외부 승인 요청이 없으면 조사가 끝나도 데이터를 변경해서는 안 된다(MUST NOT).

#### Scenario: Standard draft needs no approval

- **WHEN** 백필 작업이 없고 승인이 필요 없는 표준 초안으로 조사가 성공할 때
- **THEN** 실행 제안과 복구 영수증 없이 `completed`로 보고해야 한다.

#### Scenario: Pending backfill proposal

- **WHEN** 조사가 완료되고 초안에 외부 승인이 필요한 백필 제안이 있을 때
- **THEN** 승인된 실행 요청이 없으면 제안만 남기고 `awaiting_approval`로 보고해야 한다.
