---
type: openspec-spec-driven-tdd-spec
category: spec
title: Reliability Incident Detection
description: Null spike 탐지에서 미관측 baseline null rate와 측정된 0.0을 구분하고 schema drift/freshness 규칙을 보존합니다.
---

## MODIFIED Requirements

### Requirement: Null spike detection

시스템은 baseline과 current 모두에 null rate가 관측된 column에 대해서만 `null_spike`를 평가해 비교 기준 대비 증가량이 configured delta 이상인 양의 증가일 때만 `null_spike`를 생성해야 한다(SHALL). Baseline에 없는 column은 `0.0`으로 간주해 `null_spike`를 생성해서는 안 되며(MUST NOT), baseline의 실제 `0.0`과 delta 0 설정은 유효하게 평가하고, column 집합이 달라도 다른 탐지 규칙은 유지해야 한다(SHALL).

#### Scenario: Material null spike

- **WHEN** 한 column의 null rate가 양의 threshold 이상 증가할 때
- **THEN** target column과 baseline/current null rate를 가진 evidence를 생성해야 한다.

#### Scenario: Zero threshold without increase

- **WHEN** 한 column의 null rate가 비교 기준과 같거나 낮고 threshold가 0일 때
- **THEN** 해당 column의 `null_spike` incident를 생성하지 않아야 한다.

#### Scenario: Zero threshold with positive increase

- **WHEN** 한 column의 null rate가 0.125에서 0.25로 증가하고 threshold가 0일 때
- **THEN** 해당 column의 `null_spike` incident와 delta 0.125 evidence를 생성해야 한다.

#### Scenario: Positive delta equality

- **WHEN** 한 column의 null rate가 0.125에서 0.25로 증가하고 threshold가 0.125일 때
- **THEN** 해당 column의 `null_spike` incident를 생성해야 한다.

#### Scenario: Column missing from baseline

- **WHEN** baseline `null_rates`에 없는 column이 current `null_rates`에 양의 null rate로 존재할 때
- **THEN** 임의의 `0.0`을 근거로 해당 column의 `null_spike` incident 또는 evidence를 생성하지 않아야 한다.

#### Scenario: Measured zero baseline null rate

- **WHEN** baseline `null_rates`에 `0.0`으로 측정된 column의 null rate가 current에서 threshold 이상 증가할 때
- **THEN** `baseline_null_rate=0.0`을 근거로 해당 column의 `null_spike` incident와 evidence를 생성해야 한다.

#### Scenario: Added or removed columns preserve schema drift and freshness

- **WHEN** current에 새 column이 추가되거나 baseline의 column이 current에서 제거되고 `schema_hash` 변경 및 `freshness_delay` 조건이 함께 존재할 때
- **THEN** 미관측 column의 `null_spike` 오탐 없이 `schema_drift`, `freshness_delay` 및 공통 관측 column의 `null_spike`를 생성해야 한다.
