# Project Guidance

| Path | Description |
| --- | --- |
| [`docs/VISION.md`](docs/VISION.md) | 모든 작업에서 읽는다. 프로젝트의 장기 방향, trust model과 AI delegation 원칙을 소유한다. |
| [`docs/language.md`](docs/language.md) | 모든 작업에서 읽는다. Repository 문서와 structured metadata의 언어 정책을 소유한다. |
| [`DEVELOPMENT.md`](DEVELOPMENT.md) | 개발 환경, tool, package layout 또는 code convention이 작업에 영향을 줄 때 읽는다. Repository 개발 방식과 구현 context를 소유한다. |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | 시스템 구조, 실행 경계 또는 domain ownership이 판단에 영향을 줄 때 읽는다. Architecture와 domain boundary를 소유한다. |
| [`docs/mvp.md`](docs/mvp.md) | 현재 제품 scope, 우선순위 또는 acceptance를 판단할 때 읽는다. MVP 목표와 acceptance boundary를 소유한다. |

## Work Management

- 공개 작업의 목적·범위·수용 기준·이슈 의존성은 **GitHub Issue**, 변경·검증·통합 경계는 **GitHub PR**, 상태·우선순위·목표일은 **저장소에 연결된 비공개 개인 GitHub Project**에서 관리한다. 타입과 라벨은 [GitHub Templates](.github/templates/README.md)를 따른다.
- System capability 정본은 [`openspec/specs/`](openspec/specs/), 아키텍처·정책 정본은 [`docs/`](docs/)가 소유한다. 공개 Issue·PR·커밋·`inbox/`에 비공개 개인 Project의 내부 메모, 일정, 우선순위 큐나 보드 메타데이터를 복제하지 않는다.

## Inbox

Inbox 문서는 깊은 조사, 다중 관점 리뷰 bundle, 세션 간 git-backed checkpoint처럼 저장소 파일 형태가 필요한 **비정본 작업 보조물**이다. 작업 목록·상태·우선순위 정본이나 정책·요구사항·결정의 기준으로 사용하지 않으며, 판단 기준은 항상 해당 정본 문서를 따른다.
