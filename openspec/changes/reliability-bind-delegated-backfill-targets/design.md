---
type: openspec-spec-driven-tdd-design
category: design
title: Delegated Backfill Target Binding
description: 위임 전 대상 대조와 복구 API의 승인 검증 책임을 나눈다.
---

## Technical Delta

`Incident`에는 물리 테이블명이 없다. 두 식별자를 모두 가진 `ProfileSnapshotRequest`를 연결점으로 삼고, 논리 자산명의 접두사를 잘라 테이블명을 추론하지 않는다. 연도는 사건의 문자열 파티션과 대조하고 파일 단위 범위는 백필 제안과 실행 요청 사이에서만 대조한다.

`execute_delegated_task`의 공개 인자는 유지한다. 위임 계층은 조사 시작 전에 요청 종류와 대상 충돌을 판정하고, 조사 완료 후에는 `execute_approved_backfill`에 승인 상태·후보·실제 데이터 검증을 맡긴다. 조사 입력과 재생 형식은 그대로 둔다.
