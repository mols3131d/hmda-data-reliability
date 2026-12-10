---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Source Year Configuration Tasks
description: 명시적 연도 입력의 동작과 설정 문서의 일치를 확인한다.
tasks_completed: 2
tasks_total: 2
---

## Tasks

- [x] 실행 요청에서 원본 데이터 연도를 명시적 인자로 받는다.
  - **Done when:** 폐기된 환경변수의 값과 관계없이 기본 연도는 `2025`이고 유효한 명시적 입력이 적용된다. 유효하지 않은 명시적 연도는 validation error로 보고한다.

- [x] 환경변수 예시와 문서 및 정본 명세를 실행 계약과 일치시킨다.
  - **Done when:** `.env.example`과 환경변수 가이드가 지원되는 경로 설정을 안내하고 정본 명세에 연도 입력 및 검증 동작이 반영된다.
