---
type: openspec-spec-driven-tdd-spec
category: spec
title: data-operations-incident-lifecycle
description: 탐지 여부에 따라 산출물 접근 범위와 잠금 실패의 전달 방식을 구분한다.
---

## ADDED Requirements

### Requirement: Conditional artifact access

생애주기 실행은 사고가 탐지된 경우에만 dbt 산출물에 접근하고 모든 사고에 일관된 산출물 쌍을 사용해야 한다(SHALL).

#### Scenario: No incident and absent artifact directory

- **WHEN** 산출물 디렉터리가 없는 상태에서 사고가 탐지되지 않을 때
- **THEN** 디렉터리나 잠금 파일을 만들지 않고 영향 분석과 투영 식별자 계산을 생략해야 한다.
- **AND** 관측 행 수와 빈 사고 목록을 반환해야 한다.

#### Scenario: No incident and existing artifacts

- **WHEN** 산출물과 잠금 파일이 이미 있지만 사고가 탐지되지 않을 때
- **THEN** 산출물과 잠금 파일을 열지 않고 관측 행 수와 빈 사고 목록을 반환해야 한다.

#### Scenario: Multiple incidents while artifacts are promoted

- **WHEN** 여러 사고를 분석하는 도중 다른 실행이 산출물 교체를 시도할 때
- **THEN** 모든 영향 분석과 투영 식별자는 동일한 manifest와 실행 결과 쌍을 가리켜야 한다.

#### Scenario: Reader lock failure

- **WHEN** 공유 잠금 획득에 실패하거나 잠금 안의 작업이 성공한 뒤 해제에 실패할 때
- **THEN** 호출자는 원인을 추적할 수 있는 `DataOperationError`를 받아야 한다.

#### Scenario: Analysis and unlock both fail

- **WHEN** 잠금 안의 작업이 실패하고 이어서 공유 잠금 해제도 실패할 때
- **THEN** 호출자는 잠금 안에서 먼저 발생한 오류를 받아야 한다.
