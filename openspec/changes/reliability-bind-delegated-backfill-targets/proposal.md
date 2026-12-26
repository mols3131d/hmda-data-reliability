---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Bind Delegated Backfills to Investigated Targets
description: 결측 급증 조사에서 논리 자산과 물리 테이블을 구분하고 위임 결과를 실제 권한에 맞춘다.
---

## Why

표준 요청은 dbt 자산을 `source.hmda_reliability.raw.hmda_loans`, DuckDB 테이블을 `raw.hmda_loans`로 식별한다. 현재 위임 실행은 두 이름이 같아야 조사를 시작하므로 같은 대상을 가리키는 승인 요청도 거절한다.

## What Changes

- 조사한 사건과 논리 자산을 대조하고 승인 제안·실행 요청·프로필의 물리 테이블과 파티션을 검증한다.
- 표준 결측 급증 초안의 조사 완료와 실제 승인 대기 제안을 구분한다. 결측 급증 조사에서 스키마 복구 요청은 거부한다.

## Boundaries

모델과 `TaskEnvelope`에 승인 권한을 추가하지 않는다. 미완료 조사의 변경 차단, 기존 `null-spike/v1` 재생과 독립적인 스키마 복구 기능을 유지한다.

## Capabilities

### Modified Capabilities

#### `reliability-agentic-review`

- 결측 급증의 대상 검증과 위임 결과를 외부 승인 및 실제 초안에 연결한다.
