---
type: openspec-spec-driven-tdd-design
category: design
title: Tooling and Package Boundaries
description: 검사 대상과 패키지 경계를 유지하면서 직접 의존성과 전이 의존성을 구분한다.
---

## Technical Delta

- `mise run lint`와 CI의 `ty check`를 그대로 사용한다. 의존성이나 소스가 바뀌면 CI가 프로젝트 전체를 검사하므로 별도 파일 목록이나 타입 예외를 추가하지 않는다. 이전 환경의 캐시를 정리하는 기능은 유지한다.
- 조치 초안은 Python 함수로 생성하고 dbt는 DuckDB 어댑터를 불러온다. LangGraph, PyIceberg, Pyromark를 요청하는 플러그인은 없다. Pydantic Settings는 Airflow가 선택한 FastAPI 옵션, SQLAlchemy는 Airflow와 Alembic, SQLGlot은 dbt의 MetricFlow가 요구하는 범위로 uv가 해석한다.
- Tach에서 최상위 빈 패키지 세 개의 선언만 제거한다. `hmda_data.contracts`는 상위 모듈에 속하므로 별도 선언 변경이 없다. `reliability.contracts`와 평가 호환 경로 `reliability.evaluation`은 활성 모듈이다.
