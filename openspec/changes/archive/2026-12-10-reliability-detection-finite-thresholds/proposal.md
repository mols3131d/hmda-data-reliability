---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Finite Detection Threshold Inputs
description: DetectionThresholds의 모든 수치 입력에서 비유한 값(Infinity/NaN)을 거부하고 대용량 유한 freshness 임계값의 OverflowError를 방지합니다.
---

## Why

`DetectionThresholds.freshness_max_age_minutes`가 `Infinity` 같은 비유한 수치를 허용해 freshness 탐지 시 `timedelta(minutes=...)`에서 `OverflowError`로 탐지가 중단된다. 모든 threshold 필드에서 비유한 입력을 입력 검증 단계에서 거부하고 기존 0 및 양수 threshold-inclusive 의미론을 보존해야 한다.

## What Changes

- `DetectionThresholds`의 모든 수치 필드(`volume_drop_ratio`, `null_spike_delta`, `freshness_max_age_minutes`)에서 `Infinity`, `-Infinity`, `NaN` 등 비유한 입력을 검증 단계에서 거부한다.
- 유한하지만 `timedelta.max`를 초과하는 매우 큰 `freshness_max_age_minutes`에서도 freshness 탐지가 `OverflowError` 없이 정상 동작하도록 보장한다.
- 정상 `0` 및 양의 유한 임계값의 기존 inclusive 탐지 의미론을 유지한다.

## Boundaries

- **In Scope:** `DetectionThresholds`의 유한성 검증, freshness `timedelta` 오버플로 방지, 관련 회귀 테스트 및 `reliability-incident-detection` 명세 보완.
- **Out of Scope:** 기본 임계값 변경, incident severity 변경, quality gate 정책 변경, null-rate 누락 baseline 처리(#293).

## Capabilities

### Modified Capabilities

#### `reliability-incident-detection`

- `DetectionThresholds`의 모든 수치 필드에서 비유한 입력 거부와 정상 `0`/양수 유한 임계값의 기존 탐지 의미론 유지를 계약으로 추가한다.

## Impact

- 비유한 threshold 입력이 런타임 `OverflowError` 대신 Pydantic `ValidationError`로 조기에 거부된다.
- 기존 유효 설정을 사용하는 `quality_gate`, `incident_lifecycle`, `evaluation` 호출자는 그대로 동작한다.
