---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Reject Null Source Years in Full Loads
description: 전체 적재에서 파일명 기반 source_year가 NULL인 행을 검증 오류로 처리한다.
---

## Why

전체 적재가 `source_year`가 NULL인 행을 성공으로 반환하면 후속 table-state identity 생성에서 해당 행의 partition을 식별할 수 없다.

## What Changes

- 전체 적재의 교체 후 검증에서 `source_year`가 NULL인 행이 있으면 검증 오류를 반환한다.
- 원천 `activity_year`와 파일명에서 추출한 `source_year`를 각각 보존한다.

## Capabilities

### Modified Capabilities

#### `hmda-data-ingestion`

- `Bronze load with provenance`에 전체 적재의 `source_year` 유효성 검사를 명시한다.
