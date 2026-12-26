---
type: openspec-spec-driven-tdd-spec
category: spec
title: reliability-recovery-backfill
description: 후보 적재, 승인 거부 사유와 복구 프로필의 연도 기준을 명확히 한다.
---

## ADDED Requirements

### Requirement: Approved candidate table identity

승인 백필은 적재기가 허용하는 스키마와 테이블 식별자를 후보 스테이징에서도 동일하게 해석해야 한다(SHALL).

#### Scenario: Quoted candidate table

- **WHEN** 유효한 승인과 후보로 `raw.hmda-loans`를 백필할 때
- **THEN** 해당 테이블의 승인 파티션을 교체하고 검증한 후보와 복구 결과의 내용이 일치해야 한다.

### Requirement: Structured approval failure reasons

승인 백필이 거부되면 호출자는 기존 예외 메시지와 독립적으로 `ApprovalGateError.reason`에서 거부 사유를 판별할 수 있어야 한다(SHALL). 사유 없이 직접 생성한 기존 예외의 `reason`은 `None`이다.

내용 복구와 지연 복구 모두 후보와 대상의 내용을 대조한다. 최대 적재 시각(`max(ingested_at)`)과 신선도 조건은 지연 복구에서만 추가로 검사한다.

#### Scenario: Missing or mismatched approval

- **WHEN** 승인이 없거나 필요한 동작, 제안 또는 요청 범위와 일치하지 않을 때
- **THEN** 원천을 읽기 전에 `incomplete_approval`로 거부해야 한다.

#### Scenario: Invalid staged candidate

- **WHEN** 후보의 내용이 승인된 값과 다르거나 지연 복구 후보가 승인된 적재 시각 또는 신선도 조건을 충족하지 못할 때
- **THEN** `invalid_candidate`로 거부하고 대상에 쓰지 않아야 한다.

#### Scenario: Target changes during replacement

- **WHEN** 승인된 원본을 확인한 뒤 교체 트랜잭션에서 대상 내용의 변경 또는 지연 복구 대상의 최대 적재 시각 변경을 발견했을 때
- **THEN** `stale_target`으로 거부하고 바뀐 상태를 보존해야 한다.

#### Scenario: Divergence across recovery types

- **WHEN** 내용 또는 지연 복구에서 대상이 승인된 변경 전 상태와 복구 후 상태 모두에 해당하지 않을 때
- **THEN** 두 경로는 모두 `diverged_target`으로 거부하고 대상에 쓰지 않아야 한다.

#### Scenario: Inconsistent source year representations

- **WHEN** 원천 연도를 숫자로 대조할 때와 프로필의 문자열로 대조할 때 선택하는 행이 다를 때
- **THEN** `profile_population_mismatch`로 거부하고 대상에 쓰지 않아야 한다.

### Requirement: Backfill year alias semantics

복구 요청의 `activity_year`는 승인된 `source_year`를 가리키는 별칭으로만 해석해야 한다(SHALL).

#### Scenario: Different year values in the target or candidate

- **WHEN** 대상이나 후보에 두 연도가 다른 행이 있고 요청에서 연도 별칭을 사용할 때
- **THEN** 두 입력 모두 승인된 `source_year`를 기준으로 범위를 정한다. 파일 제한은 교체에만 적용하며 프로필은 해당 원천 연도 전체를 관측한다.
- **AND** 원천 연도 프로필을 같은 연도의 `activity_year` 행 집합과 동일하다고 간주하지 않는다.
