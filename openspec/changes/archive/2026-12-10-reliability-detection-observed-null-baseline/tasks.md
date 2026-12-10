---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Observed Baseline Null Rate
description: 미관측 baseline null rate와 실제 0.0을 구분하고 컬럼 추가·제거 시 독립 규칙을 검증합니다.
tasks_completed: 1
tasks_total: 1
---

## Tasks

- [x] `BasicIncidentDetector._detect_null_spike`에서 미관측 baseline null rate와 실제 `0.0`을 구분하고 회귀 테스트와 명세를 일치시킨다.
  - **Covers:** Null spike detection.
  - **Test first:** Baseline에 없는 컬럼이 current에 양의 null rate로 존재할 때 `null_spike` 오탐이 발생하는 실패 테스트를 먼저 확인한 뒤 구현한다.
  - **Done when:** Baseline 누락 컬럼은 `null_spike`를 생성하지 않고, 측정된 `0.0` baseline 증가와 컬럼 추가·제거 시 `schema_drift`/`freshness_delay` 및 일치 컬럼 집합 회귀가 통과하며 `openspec validate --all --strict`가 통과한다.
