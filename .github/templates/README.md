# GitHub Templates

이슈는 GitHub의 **Type**으로 찾고, 관련 PR은 이슈의 **Development**와 타임라인에서 확인한다. 같은 주제를 여러 이슈와 PR에서 찾을 때는 **Labels**를 사용한다.

## Find Work

저장소의 Issues 또는 Pull requests 검색창에서 아래 조건을 사용한다. 번호와 저장소 이름은 찾으려는 작업에 맞게 바꾼다.

| 찾는 자료 | 검색 조건 |
| --- | --- |
| 종료된 결함 | `is:issue is:closed type:Bug` |
| 신규 기능과 일반 작업 | `is:issue type:Feature` 또는 `is:issue type:Task` |
| 타입이 비어 있는 이슈 | `is:issue no:type` |
| 특정 이슈의 하위 작업 | `is:issue parent-issue:OWNER/REPO#320` |
| 선행 작업을 기다리는 이슈 | `is:issue is:open is:blocked` |
| 다른 작업을 막고 있는 이슈 | `is:issue is:open is:blocking` |
| 이슈 종료와 연결된 병합 PR | `is:pr is:merged linked:issue` |
| 특정 이슈를 참조하는 부분 작업 | `is:pr in:body "Refs #303"` |
| 병합된 성능 측정 PR | `is:pr is:merged label:performance` |

## Issue Forms

| 작성 목적 | 양식 | Type | 필요한 정보 |
| --- | --- | --- | --- |
| 기존 동작이 기대와 다름 | [Bug Report](../ISSUE_TEMPLATE/bug.yml) | `Bug` | 기대와 실제 동작, 재현 절차 또는 관찰 근거 |
| 사용자가 새로 할 수 있는 일 | [Feature](../ISSUE_TEMPLATE/feature.yml) | `Feature` | 사용 사례와 검증 가능한 결과 |
| 구현 전 비교·결정 | [Research / Design](../ISSUE_TEMPLATE/research-design.yml) | `Task` | 결정할 질문과 범위, 판단 기준과 산출물 |
| 리팩터링·테스트·도구·문서 정비 | [Task](../ISSUE_TEMPLATE/work.yml) | `Task` | 목적과 범위, 완료 조건 |

양식에 타입 기본값을 지정한다. [빈 이슈](../ISSUE_TEMPLATE/config.yml), CLI, API로 접수할 때도 저장된 Type을 확인한다. 제목에는 검색할 기능명과 증상 또는 바꿀 동작을 쓴다.

- 작업을 나누면 **Sub-issues**, 선행 작업이 필요하면 **Relationships → Blocked by**에서 연결한다. 한 이슈가 두 관계를 모두 가질 수 있다.
- 버그의 기대 동작은 회귀 검증 기준이다. 관찰한 사실과 미확인 조건을 구분하고 재현에 필요한 버전과 설정만 근거 옆에 적는다.
- 접수 후 [GitHub 작업 관리 가이드](../../docs/development/vcs-git/github-work-management.md)에 따라 이슈 필드와 진행 상태를 관리한다. 공개 본문과 댓글에는 비밀 값, 실제 데이터 원문, 제한된 필드 값과 내부 메모를 넣지 않는다.

## Labels

검색할 주제가 있을 때 이슈와 해당 PR에 같은 저장소 라벨을 붙인다. 예를 들어 벤치마크 이슈와 각 측정 PR에 `performance`를 붙이면 여러 번에 나눠 병합해도 한 번에 찾을 수 있다. 조사·설계 양식은 `design`을 기본으로 지정한다.

라벨의 뜻은 저장소 **Labels**의 설명을 따른다. 타입이나 진행 상태를 라벨로 다시 분류하지 않는다. 기존 라벨의 이력은 보존한다.

## References

[PR 본문](../pull_request_template.md)에 관련 이슈 번호를 일반 텍스트로 적는다. 아래 예시의 백틱은 입력하지 않는다.

| 관계 | PR 본문 예시 | 확인할 곳 |
| --- | --- | --- |
| 기본 브랜치 병합으로 이슈 전체를 해결 | `Closes #328` | 이슈의 Development와 PR의 연결된 이슈 |
| 일부 구현, 조사, 참고 자료 | `Refs #303` | 이슈 타임라인과 PR 본문 검색 |

`Refs`는 본문 검색을 위한 표기다. GitHub는 `#303`을 이슈로 연결하며 이 표현만으로 이슈를 자동 종료하지 않는다. 후보가 여러 개면 실제 링크 대상을 확인한다.

- [PR](../../docs/development/vcs-git/pull-request.md#description)에는 변경 이유와 검증 결과를 적는다. 시점이 중요한 근거는 커밋, 해당 커밋의 코드 줄 또는 Actions 실행에 직접 연결한다.
- [Review](pull-request-review.md)는 [검토 기준](../../docs/development/vcs-git/pull-request-review.md)에 따라 작성한다. 특정 코드에 대한 지적은 인라인에서 논의하고 본문에서는 해당 댓글을 연결한다.
- [인계 댓글](issue-handoff-comment.md)은 결정, 차단 요인 또는 재개 조건이 달라졌을 때만 남긴다. 관련 논의의 고유 링크를 포함한다.

작성자, 변경 이력과 검토 시점은 GitHub 기록에서 확인한다. 계정만으로 실제 작성 주체가 드러나지 않아 판단에 영향을 주면 그 사실을 본문에 짧게 밝힌다. 제출 전에 안내 문구와 빈 섹션을 지운다.
