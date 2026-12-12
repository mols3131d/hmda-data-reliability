---
name: prj-spec-driven-tdd-rpi
description: >-
  Guide implementation under an existing OpenSpec spec-driven-tdd change.
  Use for its code, tests and review fixes. Skip standalone research, planning,
  review, documentation, agent assets and schema maintenance.
---

# OpenSpec Implementation

변경 요청 하나를 기준으로 구현한다. 일반 RPI 절차를 중복 실행하지 않는다. 아래 경로는 저장소 루트 기준이다.

## Identify the Change

1. 요청한 Change와 구현 목표를 확인한다. 후보가 여럿이면 임의로 고르지 않는다. 해당 Change가 없거나 다른 스키마를 사용하면 이 절차를 종료한다.
1. `openspec/config.yaml`과 해당 Change의 실제 스키마를 확인한다. `spec-driven-tdd`의 작업 순서와 Apply 조건은 `openspec/schemas/spec-driven-tdd/schema.yaml`을 따른다. 현재 동작의 계약은 `openspec/specs/`에서 확인한다.
1. 요청한 범위와 종료 지점을 먼저 정한다. 시작 단계가 종료 지점을 넘으면 실행하지 않는다. 계획이 준비돼도 변경 권한은 별도로 확인한다.

## Stop at the Requested Stage

| 요청 범위 | 실행과 종료 조건 |
| --- | --- |
| 구현에 필요한 조사까지 (`terminal: research`) | 결정을 바꿀 근거와 미확인 사항만 보고한다. 계획 파일과 코드는 건드리지 않는다. |
| 계획까지 (`terminal: planning`) | 누락되거나 잘못된 첫 산출물부터 영향받는 항목만 맞추고 Apply 전에 멈춘다. |
| 구현까지 (`terminal: goal`) | Apply 조건과 구현 권한이 충족되면 미완료 작업을 따른다. 동작 변경은 실패를 재현하는 테스트부터 시작하고 수정 후 같은 조건으로 검증한다. |

명세가 바뀌지 않는 `skip_specs: true` 경로에서는 빈 명세를 만들지 않는다. 실제 계약 변경이 발견되면 먼저 적용 범위와 명세 필요성을 다시 판단한다.

## Review and Resume

- 결과를 완료 조건과 대조한다. 계획 오류는 원인이 있는 산출물에서, 구현 결함은 해당 작업에서 수정한다. 검토·재시도 자체를 별도 작업으로 만들지 않는다.
- 독립 요구사항은 분리한다. 검토 의견이나 하위 작업이 권한·범위·종료 지점을 넓힐 수 없다. 범위를 벗어난 수정은 다음 결정으로 남긴다.
- 새 근거나 검증 가능한 수정이 있을 때만 반복한다. 하위 작업도 같은 실행 한도를 공유한다. 검토를 마친 시도를 합산해 요청한 한도(`max_total_loops`, 최대 30회)에 도달하거나 같은 원인으로 진행이 막히면 멈추고 재개 조건을 밝힌다.
- 완료한 동작과 실제 검사 결과를 연결한다. 미완료면 Change, 남은 작업과 다음 검증만 인계한다.
