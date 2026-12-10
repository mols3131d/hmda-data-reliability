---
type: openspec-spec-driven-tdd-spec
category: spec
title: Reliability Incident Detection
description: DetectionThresholds의 비유한 수치 입력 거부와 유한 임계값의 기존 탐지 의미론을 명시합니다.
---

## ADDED Requirements

### Requirement: Detection threshold validation

시스템은 `DetectionThresholds`의 모든 수치 입력(`volume_drop_ratio`, `null_spike_delta`, `freshness_max_age_minutes`)에 대해 유한한 값만 허용하고 `Infinity`, `-Infinity`, `NaN` 같은 비유한 입력을 입력 검증 단계에서 거부해야 한다(MUST). 유효한 `0` 및 양의 유한 임계값에 대해서는 기존 threshold-inclusive 탐지 의미론을 유지해야 하며(SHALL), 매우 큰 유한 `freshness_max_age_minutes`에서도 `OverflowError` 없이 freshness 탐지를 평가해야 한다(SHALL).

#### Scenario: Non-finite threshold input

- **WHEN** `volume_drop_ratio`, `null_spike_delta` 또는 `freshness_max_age_minutes`에 `inf`, `-inf`, `nan` 또는 이에 해당하는 비유한 입력이 제공될 때
- **THEN** `DetectionThresholds` 입력 검증이 오류로 거부하고 비유한 값으로 탐지를 실행하지 않아야 한다.

#### Scenario: Large finite freshness threshold

- **WHEN** `freshness_max_age_minutes`에 `timedelta` 표현 범위를 넘는 양의 유한한 수치가 제공되고 measured freshness로 탐지를 실행할 때
- **THEN** `OverflowError`로 중단되지 않고 `freshness_delay`를 생성하지 않아야 한다.
