---
type: openspec-spec-driven-tdd-spec
category: spec
title: reliability-evaluation-report
description: 평가 데이터베이스 격리와 변경 후 실패 시 재검증 근거를 명시한다.
---

## ADDED Requirements

### Requirement: Isolated volume drop evaluation files

행 수 감소 평가는 같은 대상에 재실행할 수 있어야 하며 대상과 작업 DB가 같은 물리 파일이면 쓰기 전에 거부해야 한다(SHALL).

#### Scenario: Target aliases a working database

- **WHEN** 다른 경로로 지정한 대상이 `clean.duckdb` 또는 `candidate.duckdb`와 같은 파일을 가리킬 때
- **THEN** 평가가 거부되고 기존 파일의 내용은 보존되어야 한다.

### Requirement: Verification failure after volume recovery

행 수 감소 복구가 커밋되면 재실행 이후의 검증 실패로 이전 변경 근거를 잃어서는 안 된다(MUST NOT).

#### Scenario: Lifecycle or target validation fails after successful replay

- **WHEN** 복구와 재실행이 성공한 뒤 생애주기가 실패하거나 대상 검증에서 `DataOperationError` 또는 `ValueError`가 발생할 때
- **THEN** 결과는 실패 단계 `after_partition_mutation`, `target_mutated=True`와 재개 조치 `resume_verification`을 포함해야 한다.
- **AND** 오류 원인과 현재 산출물 관측 결과 또는 관측 실패 근거를 남겨야 한다.

### Requirement: Stable recovery failure classification

평가는 구조화된 복구 사유와 변경 상태로 실패 사례와 후속 조치를 결정해야 한다(SHALL).

#### Scenario: Approval error wording changes

- **WHEN** 동일한 승인 거부 사유와 변경 상태를 유지한 채 예외 문구만 바뀔 때
- **THEN** 내용 복구와 지연 복구 각각에서 실패 분류와 후속 조치는 바뀌지 않아야 한다.
