---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Replay a Synthetic Null Spike
description: 합성 결측 급증 조사 한 건에서 전송 재시도와 저장 후 기한 판정을 재현한다.
---

## Why

턴별 시도 횟수와 지연만으로는 응답이 같아도 필수 저장 직후 기한을 넘겨 중단된 이유를 확인할 수 없다. 현재 dbt 자료도 조사 이후 바뀔 수 있다.

## What Changes

- 합성 사례 하나의 당시 입력과 호출별 근거를 로컬에 보존하고, 과거 조사 결과를 계속 읽는다.
- 같은 조사 흐름에서 원래의 성공과 실패를 재현하고, 최초 판정 차이와 근거 부족을 구별한다.

## Boundaries

- 합성 전용 진입점만 추가한다. 일반 조사의 저장 형식과 기본 동작, 관측 서비스, 위임·승인·복구, 모델 품질 평가는 변경하지 않는다.

## Capabilities

### Modified Capabilities

#### `reliability-agentic-review`

- 결측 급증 조사에 제한된 시도 기록과 오프라인 재생 계약을 추가한다.
