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

승인 거부 시 호출자는 예외 메시지와 독립적으로 후보 불일치, 승인 누락, 오래된 대상 상태와 복구 전후 어느 쪽에도 해당하지 않는 대상 상태를 구별할 수 있어야 한다(SHALL).

#### Scenario: Divergence across recovery types

- **WHEN** 내용 또는 지연 복구에서 대상이 승인된 변경 전 상태와 복구 후 상태 모두에 해당하지 않을 때
- **THEN** 두 경로는 동일한 이탈 사유를 반환하고 대상에 쓰지 않아야 한다.

### Requirement: Backfill year alias semantics

복구 요청의 `activity_year`는 승인된 `source_year`를 가리키는 별칭으로만 해석해야 한다(SHALL).

#### Scenario: Different year values in the target or candidate

- **WHEN** 대상이나 후보에 두 연도가 다른 행이 있고 요청에서 연도 별칭을 사용할 때
- **THEN** 두 입력 모두 승인된 `source_year`를 기준으로 범위를 정한다. 파일 제한은 교체에만 적용하며 프로필은 해당 원천 연도 전체를 관측한다.
- **AND** 원천 연도 프로필을 같은 연도의 `activity_year` 행 집합과 동일하다고 간주하지 않는다.
