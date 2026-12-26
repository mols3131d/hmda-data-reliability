---
type: openspec-spec-driven-tdd-tasks
category: tasks
title: Align Tooling and Package Declarations
description: 잠금 환경에서 타입 검사, 설치 의존성, 배포 패키지와 개발 안내를 일치시킨다.
tasks_completed: 2
tasks_total: 2
---

## Tasks

- [x] 타입 검사기와 런타임 직접 의존성을 정리하고 잠금 파일과 도구 안내를 갱신한다.
  - **Test first:** 기존 개발 설정과 배포 메타데이터에서 비활성 검사기와 불필요한 직접 의존성 여섯 개를 검출한다.
  - **Done when:** 같은 검사에서 `ty`만 활성이고 여섯 개의 직접 선언이 없으며, 새 잠금 환경에서 CI의 전체 타입 검사 선택, dbt DuckDB 어댑터와 Airflow 제공자 로딩을 확인한다.

- [x] 빈 패키지 네 개를 제거하고 Tach 선언과 개발 문서의 담당 영역을 맞춘다.
  - **Test first:** 기존 소스에서 패키지 탐색 시 사용하지 않는 네 경로가 노출됨을 재현한다.
  - **Done when:** 소스와 wheel에 여덟 도메인과 기존 공개 API가 유지되고 네 경로가 제외된다. 기존 금지 의존성 검사와 `tach check`, `mise run lint`, 기본 pytest가 새 잠금 환경에서 통과한다.
