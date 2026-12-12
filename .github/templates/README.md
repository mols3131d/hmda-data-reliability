# GitHub Templates

이슈에는 해결할 문제와 완료 기준을, [PR](../pull_request_template.md)에는 바뀐 동작과 검증 결과를 남긴다. 상태·우선순위·일정은 저장소와 연결된 비공개 Project에서 관리한다. 공개 본문과 댓글에서 비밀 값, 실제 데이터 원문, 내부 메모를 제외한다.

## Issue Forms

| 작성 목적 | 양식 | GitHub Type | 필수 입력 |
| --- | --- | --- | --- |
| 기존 동작이 기대와 다름 | [Bug Report](../ISSUE_TEMPLATE/bug.yml) | `Bug` | 기대와 실제 동작, 재현 절차 또는 관찰 근거 |
| 사용자가 새로 할 수 있는 일 | [Feature](../ISSUE_TEMPLATE/feature.yml) | `Feature` | 사용 사례, 검증 가능한 결과 |
| 구현 전 비교·결정 | [Research / Design](../ISSUE_TEMPLATE/research-design.yml) | `Task` + `design` 라벨 | 결정할 질문과 범위, 판단 기준과 산출물 |
| 리팩터링·테스트·도구·문서 정비 | [Task](../ISSUE_TEMPLATE/work.yml) | `Task` | 목적과 범위, 완료 조건 |

기본 브랜치의 양식은 타입을 지정하고 조사·설계에는 `design`도 붙인다. [빈 이슈](../ISSUE_TEMPLATE/config.yml), CLI, API로 접수하면 같은 기준으로 타입과 라벨을 직접 지정하고 저장 결과를 확인한다. 제목에 분류를 반복할 필요는 없다.

- 기존 동작을 복구하면 `Bug`, 새 동작을 제공하면 `Feature`다. 설계와 구현의 완료 조건이 다르면 각각 이슈로 연결한다.
- 기대 동작은 버그의 회귀 검증 기준이다. 재현이 불확실하면 관찰한 사실과 미확인 조건을 구분한다.
- 판단에 필요한 제외 범위, 승인 조건, 실패 시 남는 데이터와 증거의 한계만 해당 입력에 덧붙인다. 상하위·선행 관계는 GitHub의 하위 이슈와 의존성으로 연결한다.

## Labels

이슈와 PR을 함께 찾을 때 유용한 라벨만 고른다. 타입으로 충분하면 라벨은 생략할 수 있다.

| 검색 기준 | 라벨 |
| --- | --- |
| 작업 성격 | `design` 조사·설계, `refactor` 동작 보존 구조 개선, `testing` 테스트 체계, `performance` 성능 측정·개선, `tooling` 개발 도구·CI·작업 방식, `documentation` 문서 |
| 영향 영역 | `area:pipeline` 적재·품질·dbt, `area:detection` 탐지·판단, `area:recovery` 승인·복구, `area:ai` AI 조사·위임·재생 |

예를 들어 AI 테스트가 실제 저장 경로를 오염시키면 `Bug`에 `testing`과 `area:ai`를 붙인다. PR은 실제 변경에 해당하는 라벨만 고른다. 기존 `bug`와 `enhancement` 라벨은 이전 기록 검색용으로 유지한다.

## Pull Requests and Comments

- [PR 작성 기준](../../docs/development/vcs-git/pull-request.md#description)에 따라 변경 결과와 확인 근거를 적고 작성 안내와 빈 섹션을 지운다.
- [Review](pull-request-review.md)에는 [검토 기준](../../docs/development/vcs-git/pull-request-review.md)에 따라 결론과 검증 근거를 남긴다. 인라인 지적은 링크로 연결한다.
- [인계 댓글](issue-handoff-comment.md)은 결정, 차단 요인, 재개 조건이 달라졌을 때만 남긴다. 본문이나 CI에서 확인할 수 있는 진행 기록은 반복하지 않는다.

## Optional Metadata

GitHub에 표시되지 않는 정보가 재현이나 판단에 필요할 때만 본문 끝에 `yaml` 코드 블록 하나로 적는다. 각 항목은 선택 사항이며 GitHub 필드에 자동 반영되지 않는다. 이슈 상단에 frontmatter를 쓰지 않는다. 각주 정의가 있으면 그 직전에 블록을 둔다.

| Field | 대상 | 기록 기준 |
| --- | --- | --- |
| `source_revision` | Issue | 현상을 관찰한 전체 커밋 SHA |
| `author` | Issue, PR, Review | 에이전트가 작성을 주도했고 계정만으로 구별할 수 있을 때 `<user-id>:<provider>-<service>` 문자열 목록. 제공자와 서비스는 소문자 kebab-case |
| `environment` | Issue | 확인한 `runtime`과 `version`을 함께 기록한다. 추가 설정은 `configuration` 맵에 재현에 필요한 값만 포함한다. |
| `revision` | PR, Review | 비교 대상인 `base`와 `head`의 전체 커밋 SHA를 함께 기록한다. PR 설명을 갱신할 때는 현재 기준을 쓰고 과거 리뷰에는 검토 당시 기준을 유지한다. |

이슈 예시에서 실제로 확인한 필드만 사용한다.

```yaml
author:
  - mols3131d:openai-chatgpt
environment:
  runtime: Python
  version: "3.13"
  configuration:
    ingestion_mode: full
```
