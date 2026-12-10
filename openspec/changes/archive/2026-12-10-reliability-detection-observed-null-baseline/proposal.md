---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Observed Baseline Null Rate Comparison
description: baseline에 관측되지 않은 컬럼의 null rate를 0.0으로 가정하지 않고 실제 측정된 0.0과 미관측을 구분합니다.
---

## Why

현재 `BasicIncidentDetector._detect_null_spike`는 `baseline.null_rates.get(column, 0.0)`을 사용해 baseline에 관측값이 없는 컬럼을 실제 결측률 `0.0`으로 취급한다. 이로 인해 스키마 진화나 부분 프로파일링 상황에서 미관측 컬럼에 대한 `null_spike` 오탐이 발생할 수 있다.

## What Changes

- `null_spike` 탐지는 baseline과 current 모두에 null rate가 관측된 컬럼에 대해서만 비교한다.
- Baseline에 없는 컬럼은 `0.0`으로 대체하지 않고 `null_spike` 비교에서 제외하며, `schema_drift`, `freshness_delay`, `volume_drop` 및 관측된 공통 컬럼의 `null_spike` 탐지는 유지한다.
- Baseline에 실제 측정값 `0.0`이 존재하는 컬럼은 기존 delta threshold 규칙에 따라 양의 결측 증가를 탐지한다.

## Boundaries

- **In Scope:** `BasicIncidentDetector`의 baseline null-rate 존재 여부 구분, 관련 회귀 테스트 및 `reliability-incident-detection` 명세 갱신.
- **Out of Scope:** `quality_gate`의 필수 컬럼 정책 변경, 탐지 임계값 개편, 새 지표 추가, `DetectionRequest`에서 컬럼 불일치 쌍을 거부하는 계약 변경(스키마 drift/freshness 공존을 보존하기 위해 detector 비교 제외를 선택).

## Capabilities

### Modified Capabilities

#### `reliability-incident-detection`

- `Null spike detection` 요구사항에서 미관측 baseline null rate와 실제 측정된 `0.0`을 구분하고 컬럼 추가·제거 시 `schema_drift`와 `freshness_delay` 독립성을 유지한다.

## Impact

- `quality_gate`는 기존과 동일하게 필수 컬럼 커버리지를 사전 검증한다.
- `run_incident_lifecycle` 및 직접 `detect_basic_incidents` 호출자는 컬럼 집합이 달라도 `schema_drift`와 `freshness_delay`를 정상 평가하면서 미관측 컬럼 오탐을 피할 수 있다.
