---
type: openspec-spec-driven-tdd-design
category: design
title: Existing Detector Architecture
description: Request 거부가 아닌 detector 컬럼 단위 스킵으로 스키마 진화·freshness 독립성을 유지합니다.
---

## Technical Delta

### D1. Detector-level omission of unobserved baseline columns

- **Decision:** `DetectionRequest`에서 컬럼 집합 불일치를 거부하지 않고 `BasicIncidentDetector._detect_null_spike`에서 `baseline.null_rates`에 없는 컬럼을 비교 대상에서 제외한다.
- **Rationale:** `quality_gate`는 이미 필수 컬럼 커버리지를 사전 검증하며, `incident_lifecycle`과 일반 detector 호출에서는 컬럼 추가·제거로 인한 `schema_drift`와 `freshness_delay`를 함께 탐지할 수 있어야 한다.
