---
type: openspec-spec-driven-tdd-design
category: design
title: Recovery Failure Evidence
description: 평가 경로의 동일성 검사와 복구 이후의 오류 처리 경계를 정한다.
---

## Technical Delta

### Database Identity

작업 디렉터리를 만들기 전에 대상과 각 작업 DB의 파일명을 DuckDB가 해석하는 로컬 경로로 변환한 뒤 `Path.resolve()`로 비교한다. DuckDB는 대소문자를 구분하지 않고 맨 앞의 `duckdb:`를 한 번만 제거한다. 나머지 경로가 `~`로 시작하면 홈 디렉터리 문자열로 치환하고 `file:/`로 시작하면 `file:`을 제거한다. 아직 생성되지 않은 파일을 가리키는 심볼릭 링크도 이 단계에서 확인한다. 이미 있는 파일은 `Path.samefile()`로 하드 링크까지 확인한다. 기존 파일의 존재 자체를 거부하는 다른 평가의 검사는 그대로 둔다.

### Verification Boundary

첫 복구 결과가 파티션 변경 여부의 근거다. 재실행 결과는 별도로 보존한다. 생애주기 오류는 대상 검증 호출 전에 처리하고, 대상 검증의 오류만 `target_dbt_failure`와 해당 컨텍스트에 기록한다. 두 경로 모두 `observe_current_projection`으로 공유 잠금 아래 현재 산출물을 다시 확인한다. 검증 도중 승격이 끝났을 수 있기 때문이다.

### Failure Classification

승인 거부 사유는 `reliability`가 소유한다. 평가는 공통 분류기에서 사유를 사례 이름으로 변환하고 백필의 변경 상태와 후속 조치를 반영한다. 재실행에서 거부되면 첫 복구의 변경 단계를 유지하면서 새 검증과 승인이 필요한 사유를 구분한다. 지연 평가가 보존하는 시간 관측값은 해당 평가에서 계속 조립한다.
