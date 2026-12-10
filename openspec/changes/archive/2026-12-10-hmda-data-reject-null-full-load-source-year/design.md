---
type: openspec-spec-driven-tdd-design
category: design
title: Full Load Source Year Validation
description: 전체 적재 경로의 기존 교체 후 검증 구간에서 새 target을 조회한다.
---

## Technical Delta

전체 적재의 기존 교체 후 검증 구간에서 새 target의 `source_year IS NULL` 행을 찾고, 발견한 원천 파일 경로를 오류 context에 담는다.
