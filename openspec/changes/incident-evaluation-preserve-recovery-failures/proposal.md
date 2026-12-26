---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Preserve Recovery Failure Evidence
description: 행 수 감소 평가에서 작업 DB 충돌을 막고 복구 후 실패와 재개 방법을 기록한다.
---

## Why

행 수 감소 평가에서 대상과 후보가 같은 파일이면 검증 기준이 오염될 수 있다. 복구가 커밋된 뒤 재검증이 실패하면 변경 사실을 담은 결과가 남지 않는다. 승인 거부 문구에 의존한 분류도 같은 실패에 서로 다른 후속 조치를 제시할 수 있다.

## What Changes

- 대상 DB 재사용은 허용하되 기준·후보 DB와 물리적으로 같은 파일은 쓰기 전에 거부한다.
- 복구 후 생애주기나 대상 검증이 실패하면 이미 변경한 파티션과 관측 가능한 산출물 근거를 결과로 남긴다.
- #351에서 제공하는 승인 거부 사유와 변경 상태를 사용해 공통 평가 및 지연 평가의 후속 조치를 결정한다.

## Boundaries

네 평가 흐름을 강제로 통합하지 않는다. 다른 평가의 새 DB 요건, 기존 공개 import 경로와 보고서 형식을 유지한다.

## Capabilities

### Modified Capabilities

#### `reliability-evaluation-report`

- 평가 데이터베이스 격리와 변경 후 실패 시 재검증 근거를 명시한다.
