---
type: openspec-spec-driven-tdd-proposal
category: proposal
title: Align Tooling and Package Declarations
description: 실제 실행하는 타입 검사와 런타임 의존성, 패키지 경계 및 개발 안내를 일치시킨다.
---

## Why

로컬 린트와 CI는 `ty`를 실행하지만 개발 환경에는 별도의 엄격한 `mypy` 설정이 남아 있다. 구현이 없는 패키지와 직접 사용하지 않는 의존성도 현재 지원하는 범위를 파악하기 어렵게 한다.

## What Changes

- 현재 린트와 CI가 실행하는 `ty`를 단일 타입 검사기로 제안한다. 패키지 선언과 잠금 파일, 검사 선택 규칙을 함께 확인한다.
- `langgraph`, `pydantic-settings`, `pyromark`, `sqlalchemy`, `sqlglot`의 직접 사용과 플러그인 로딩을 확인하고 비활성 `pyiceberg`의 필요성을 별도로 판단한다. 전이 의존성은 잠금 결과로 확인한다.
- `configs`, `shared`, `utils`, `hmda_data/contracts`의 외부 참조 가능성을 검토하고 미사용 패키지 제거에 맞춰 `tach.toml`과 `DEVELOPMENT.md`를 정리한다.

## Boundaries

활성 도메인의 공개 API와 런타임 동작을 보존한다. 금지된 모듈 의존성을 허용하거나 검사 대상에서 활성 코드를 제외하지 않는다.
