---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Scope Artifact Locking to Detected Incidents
description: 무사고 조회의 파일 생성을 막고 여러 사고를 같은 dbt 산출물로 분석한다.
---

## Why

탐지 결과가 비어도 공유 잠금을 열면서 디렉터리와 파일이 생긴다. 사고가 있으면 분석과 투영 식별자 조회가 같은 잠금을 거듭 획득하고, 외곽 잠금 실패는 호출자가 기대하는 예외로 변환되지 않는다.

## What Changes

- 사고가 없으면 dbt 산출물에 접근하지 않고 관측 결과를 반환한다.
- 복수 사고의 영향 분석과 투영 식별자 계산을 한 번의 공유 잠금 안에서 처리한다. 잠금 획득 실패와 분석을 마친 뒤의 해제 실패는 `DataOperationError`로 전달한다. 분석이 먼저 실패했다면 그 오류를 보존한다.

## Boundaries

`DbtImpactAnalyzer.analyze` 단독 호출의 공유 잠금과 `ImpactAnalysisError`, 기존 `LifecycleResult` 필드와 탐지 순서를 유지한다. 평가 결과 분류는 별도 작업이다.

## Capabilities

### Modified Capabilities

#### `data-operations-incident-lifecycle`

- 탐지 여부에 따라 산출물 접근 범위와 잠금 실패의 전달 방식을 구분한다.
