---
type: openspec-spec-driven-tdd-spec
category: spec
title: reliability-agentic-review
description: 결측 급증 합성 조사의 한정된 로컬 기록과 오프라인 판정 재현을 보장한다.
---

## ADDED Requirements

### Requirement: Bounded synthetic investigation records

시스템은 명시적으로 선택한 `null-spike-zero-baseline@v1` 합성 조사만 `null-spike/v1` 형식으로 기록해야 한다(SHALL). 새 기록은 비공개 생성 전용이며 읽기와 쓰기 모두 UTF-8 파일당 256 KiB, 조사당 2 MiB, 64개 파일, 시각 표본 256개 이내여야 한다(SHALL). 호출 소속, 길이, 무결성, 순서와 호환성을 검증해야 한다(SHALL).

#### Scenario: Historical results survive disabled recording

- **WHEN** 새 기록을 끄고 기존 조사를 읽을 때
- **THEN** 기존 무버전 manifest는 현행 최대치 115 MiB + 64 KiB 이내에서 결과를 복원하고 재생은 `legacy`로 거절한다. 완전한 v1 기록은 계속 재생한다.
- **AND** 누락, 손상, 크기 초과, 구버전, 미지원 버전과 순서 오류를 서로 구분하며 과거 경로를 따라가지 않는다.

#### Scenario: Synthetic data stays local

- **WHEN** 합성 조사를 기록할 때
- **THEN** 고정 프로필·근거 참조, 코드 리비전, 합성 Prompt·메시지, 도구 정의와 호출·응답, 합성 모델 응답 원문과 정제된 실패, 예산·시도·시각·판정·결과 및 무결성 정보만 허용한다.
- **AND** 자격 증명, 주소, 로컬 경로, 예외 원문, 원천 행, 평가 정답과 외부 관측 본문을 포함하지 않는다. 허용 범위 밖 입력은 저장 전에 거절한다.

### Requirement: Ordered attempt and decision evidence

시스템은 조사 시작을 0초로 하여 유한하고 감소하지 않는 상대 시각을 판정 지점 순서대로 보존하고, 각 턴의 전송 시도와 도구 호출을 식별해야 한다(SHALL). 필수 근거 저장 실패를 완료로 처리하거나 선택적 관측 실패로 조사를 재호출해서는 안 된다(MUST NOT).

#### Scenario: Retry and interruption

- **WHEN** 전송 대역을 호출하고 실패 후 재시도를 판단할 때
- **THEN** 시도 직전에 시작을 확정하고 요청 digest, timeout, 시작·종료 시각, 응답 또는 오류 코드와 재시도 가능성, 실제 대기와 재시도 결정을 다음 시도 전에 보존한다.
- **AND** 시작만 있으면 전송 여부 미확정으로 재생을 거부하며 성공이나 자동 재호출의 근거로 사용하지 않는다.

#### Scenario: Evidence and diagnostics fail independently

- **WHEN** 필수 기록 또는 최종 게시가 실패할 때
- **THEN** 후속 호출을 막고 저장 실패와 회수 가능한 원문을 남긴다. 선택적 관측 기록만 실패하면 필수 결과와 재생 가능성을 유지한다.

### Requirement: Deterministic offline investigation replay

재생은 같은 조사·재시도 로직으로 기록한 입력과 시각을 한 번씩 순서대로 소비하고, 재계산한 요청·대기·기한·도구·결과·근거 참조·중단 사유를 대조해야 한다(SHALL). 실제 전송, 원격 관측, 현재 도구와 dbt 조회, 위임·복구 호출, 원본·대상 데이터·승인 상태 변경은 금지한다(MUST NOT).

#### Scenario: Deadline after response storage

- **WHEN** 예산 10초에서 8초에 같은 도구 요청을 받고 필수 저장 직후 각각 9초와 11초를 읽을 때
- **THEN** 전자는 도구 실행 후 완료하고 후자는 원문을 유지한 채 도구 진입 전 `workflow_budget_exhausted`로 중단한다. 두 기록 모두 원래 결과와 일치하면 `replayed`다.
- **AND** 11초 기록을 9초의 기대 판정과 비교하면 저장 직후 기한 판정을 최초 차이로 `diverged`를 반환한다. 불완전하거나 호환되지 않는 근거는 이유와 함께 `unreplayable`로 구분한다.

#### Scenario: Historical inputs and failures

- **WHEN** 조사 이후 합성 dbt 산출물을 교체하고 재생할 때
- **THEN** 사건 시점 프로필과 당시 도구가 반환한 별도 projection 식별자·관측 시각·결과를 유지한다.
- **AND** 0바이트 응답, 동일 도구 반복, 전송 실패 뒤 재시도 성공을 각각 원래의 실패 또는 성공으로 재현한다.

#### Scenario: Deadline at final publication

- **WHEN** 완료 결과의 원자적 게시 직전까지 기한 안이고 연결 직후 처음 만료될 때
- **THEN** 완료 파일을 회수하고 기한 만료를 게시한 원래 판정을 재현한다. 선택적 진단과 재생 근거 보관은 이 완료 기한을 연장하지 않는다.
