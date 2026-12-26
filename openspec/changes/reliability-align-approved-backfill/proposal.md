---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Align Approved Backfill Targets and Failures
description: 승인된 테이블과 관측 연도의 의미를 고정하고 복구 거부 사유를 구분한다.
---

## Why

적재에 성공한 `raw.hmda-loans`도 백필 후보를 내보낼 때 식별자 인용이 빠져 실패할 수 있다. 승인 후 대상이 달라졌을 때는 내용 복구와 지연 복구가 서로 다른 문구를 사용해 호출자가 같은 상황을 다르게 해석한다.

## What Changes

- 후보를 스테이징할 때도 `qualify_table_name`으로 승인된 테이블을 식별한다.
- `ApprovalGateError`에 기계가 판별할 수 있는 사유를 제공한다. 평가 코드가 사유를 사용하는 변경은 #352에서 다룬다.
- 파티션 백필과 테이블 복구에서 연도 별칭이 선택하는 행을 명시하고 도메인 개요에 실제 적재 호출 방향을 반영한다.

## Boundaries

외부 승인, 커밋 결과가 불분명할 때의 별도 연결 재조회, `already_recovered` 재실행과 `BackfillValidationResult` 공개 필드를 유지한다. 원천의 두 연도 값은 바꾸지 않는다.

## Capabilities

### Modified Capabilities

#### `reliability-recovery-backfill`

- 후보 적재, 승인 거부 사유와 복구 프로필의 연도 기준을 명확히 한다.

#### `reliability-schema-recovery`

- 관측 연도 별칭과 테이블 전체 복구 범위를 구분한다.
