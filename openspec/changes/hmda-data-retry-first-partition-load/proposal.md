---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Retry the First Partition Load
description: 첫 적재를 거부한 뒤에도 같은 대상에 정상 파일을 적재할 수 있게 한다.
---

## Why

새 DuckDB에 필수 컬럼이 누락된 CSV를 처음 적재하면 검증이 끝나기 전에 원천 스키마로 빈 테이블이 생긴다. 파일을 바로잡아도 기존 테이블에 새 컬럼이 없어 같은 대상에 행을 넣을 수 없다.

## What Changes

- 첫 적재 검증이 실패하면 대상 테이블을 남기지 않는다. 정상 파일로 재시도할 때 사용자 지정 스키마도 생성할 수 있어야 한다.
- 기존 테이블에서는 검증 실패와 예상 상태 불일치 모두 이전 행과 출처 정보를 보존한다.

## Boundaries

전체 적재의 실패 처리, Bronze 원천 값과 승인 후보의 메타데이터 보존, 쓰기 잠금 범위는 유지한다. 과거에 남은 빈 테이블을 자동 삭제하지 않는다.

## Capabilities

### Modified Capabilities

#### `hmda-data-ingestion`

- 첫 파티션 적재가 거부된 뒤 같은 대상에 재시도할 때의 상태를 명시한다.
