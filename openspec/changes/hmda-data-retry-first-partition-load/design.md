---
type: openspec-spec-driven-tdd-design
category: design
title: First Partition Load Transaction
description: 첫 적재의 대상 초기화와 파티션 교체를 하나의 DuckDB 트랜잭션으로 묶는다.
---

## Technical Delta

파티션 교체 트랜잭션을 `CREATE SCHEMA`와 `CREATE TABLE IF NOT EXISTS` 직전부터 시작한다. 승인 후보의 메타데이터 검증이 대상 스키마를 읽으므로 기존 검사 순서를 유지하고, 실패하면 DuckDB가 이번 호출의 생성과 행 변경만 함께 롤백한다. 파일을 읽는 동안에도 트랜잭션이 열리지만 쓰기 잠금 범위와 커밋 후 행 수 조회 시점은 그대로 둔다.
