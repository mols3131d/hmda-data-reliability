---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Finite Detection Thresholds
description: DetectionThresholds의 비유한 입력 거부와 freshness 탐지 안정성을 회귀 테스트와 함께 구현합니다.
tasks_completed: 1
tasks_total: 1
---

## Tasks

- [x] `DetectionThresholds`에서 비유한 입력을 거부하고 대용량 유한 freshness 임계값에서도 안전하게 탐지한다.
  - **Covers:** Detection threshold validation.
  - **Test first:** `freshness_max_age_minutes=float("inf")`와 비유한 threshold 입력에서 입력 검증 거부 또는 `OverflowError` 발생을 확인한 뒤 구현한다.
  - **Done when:** 모든 threshold 필드가 `inf`/`-inf`/`nan`을 `ValidationError`로 거부하고, 대용량 유한 freshness 임계값에서 `OverflowError` 없이 동작하며, 기존 `0` 및 양수 탐지 회귀와 `openspec validate --all --strict`가 통과한다.
