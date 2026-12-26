---
type: openspec-spec-driven-tdd-design
category: design
title: Approved Backfill Execution Boundaries
description: 스테이징의 식별자 경계와 기존 예외에 사유를 전달하는 방법을 정한다.
---

## Technical Delta

후보를 내보내는 `COPY`도 적재기와 같은 `qualify_table_name`으로 스키마와 테이블을 각각 인용한다. 임시 파일 경로는 별도로 `quote_string_literal`로 처리한다.

`reliability.errors`에 `ApprovalGateReason`을 `StrEnum`으로 정의하고 기존 예외와 같은 패키지 경로로 공개한다. 각 게이트는 실패를 판정하는 지점에서 키워드 인자로 사유를 지정한다. 기존 위치 인자는 그대로 상위 예외에 전달해 `args`와 메시지를 유지한다. 동일한 신선도 관측 검증을 공유하는 후보와 대상은 호출 지점에서 사유를 구별한다.

두 복구 요청에서 이미 관측 열을 `source_year`로 정규화하므로 이 경계를 유지한다. `ensure_recovery_profile_population`은 이 열의 숫자·문자 비교 결과만 대조한다. `activity_year`와의 값 차이는 원천에서 허용하므로 해당 열을 비교 조건에 추가하지 않는다.
