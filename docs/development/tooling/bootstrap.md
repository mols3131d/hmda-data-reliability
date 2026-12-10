---
title: "Bootstrap"
description: "Repository clone 이후 setup, 작업 session 준비와 intentional tooling update를 scripts/bootstrap.py 하나의 entrypoint로 사용하는 방법을 설명합니다."
categories:
  - software-engineering
tags:
  - bootstrap
  - tooling
---

# Bootstrap

Repository bootstrap은 [`scripts/bootstrap.py`](../../../scripts/bootstrap.py)가 소유한다. **처음에는 `setup`, 평소에는 `session`, external tooling을 의도적으로 갱신할 때만 `update`**를 사용한다.

## Commands

| Action | Use when | Repository behavior |
| --- | --- | --- |
| `setup` | clone 후 최초 환경 준비 | locked dependency 복원, Git hook 설치, Agent Asset 복원, mise 도구 복원, OpenSpec 프로젝트 스킬 생성 |
| `session` | 일반적인 작업 시작 | locked dependency와 Agent Asset 복원, mise 도구 복원 |
| `update` | external tooling source를 의도적으로 갱신할 때 | Agent Asset source와 OpenSpec integration refresh, mise 도구 잠금 복원 |

설치한 `uv`와 `mise`를 PATH에서 사용할 수 있어야 한다. 처음 사용할 때는 저장소의 mise 설정을 검토하고 신뢰한다.

```bash
mise trust
uv run --no-sync python scripts/bootstrap.py setup
uv run --no-sync python scripts/bootstrap.py session
uv run --no-sync python scripts/bootstrap.py update
```

`update`는 `setup`이나 `session`의 상위집합이 아니다. Python dependency sync와 Git hook 설치를 수행하지 않으므로 dependency restore가 필요하면 `session`, clone 직후 전체 준비가 필요하면 `setup`을 별도로 사용한다.

## Repository-specific Behavior

- Python dependency는 `uv sync --locked`로 현재 lock 상태를 복원한다.
- HMDA 전용 Agent Asset은 [`scripts/rulesync.py`](../../../scripts/rulesync.py)를 통해 복원하거나 갱신한다. 공용 Agent Asset은 에이전트의 사용자 범위에서 로드한다. Rulesync 사용법은 [Rulesync](rulesync.md)가 설명한다.
- Node, Biome, Tombi, rumdl, Lefthook, actionlint, zizmor, Rulesync와 OpenSpec은 `mise install --locked`로 복원한다. 저장소 진입점은 개인 mise 설정과 별도로 프로젝트 잠금 파일을 읽으며 도구 설치 캐시는 재사용한다. 기존 checkout에서 전환할 때도 `setup`을 실행해 Git 훅이 mise의 Lefthook을 사용하도록 갱신한다.
- OpenSpec CLI는 mise에서 고정한 실행 버전을 사용한다. `setup`은 공유 `.agents/skills`에 생성하고 `update`는 기존 OpenSpec integration을 갱신한다. 자세한 repository 경계는 [OpenSpec](openspec.md)을 따른다.
- `update`는 Python dependency lock을 올리지 않는다. Python dependency 변경은 별도의 dependency change로 다룬다.

## Update Boundary

`update`는 session restore가 아니라 **external source와 tooling state를 새 revision으로 전진시키는 작업**이다. Rulesync lock, generated Agent Asset projection 또는 OpenSpec integration file처럼 tracked state가 바뀔 수 있으므로 실행 후 repository diff와 관련 validation을 확인한다.

Bootstrap action은 여러 tool step을 순서대로 실행하며 전체를 하나의 transaction으로 rollback하지 않는다. 실패하면 action·step과 하위 명령의 종료 코드를 stderr에 표시하고 뒤 단계는 실행하지 않는다. 실행 파일 누락 등 step을 시작할 수 없는 오류는 해당 단계와 함께 표시하고 exit 2로 종료한다. 앞에서 성공한 step의 변경은 남을 수 있으므로 diff와 현재 state를 확인한 뒤 원인을 해결하고 같은 action을 다시 실행한다.

Routine 작업 시작에는 `session`을 사용하고, 단순히 환경을 복구하려는 이유로 `update`를 실행하지 않는다.

## Boundary

이 문서는 bootstrap entrypoint의 repository contract만 설명한다. `uv`, mise, OpenSpec, Rulesync 같은 tool의 일반 설치법이나 전체 option reference는 각 공식 문서를 따른다.

Tool별 repository usage는 [Tooling](README.md)에서 해당 guide를 선택한다.
