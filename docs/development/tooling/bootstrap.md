---
title: "Bootstrap"
description: "mise 태스크로 개발 환경을 준비하고 도구를 갱신하며 기본 검증을 실행하는 방법입니다."
categories:
  - software-engineering
tags:
  - bootstrap
  - tooling
---

# Bootstrap

`uv`와 `mise`를 PATH에 준비한다. 처음 clone한 뒤 [mise.toml](../../../mise.toml)을 확인하고 신뢰한 다음 환경을 설치한다.

```bash
mise trust
mise run setup
```

| Task      | Use                                                                                                          |
| --------- | ------------------------------------------------------------------------------------------------------------ |
| `setup`   | 환경을 동기화하고 Lefthook을 설치한다.                                                                       |
| `sync`    | 잠긴 mise 도구와 Python 환경을 복원하고 [에이전트 자산](rulesync.md)을 생성한다.                             |
| `upgrade` | mise 잠금, Python 패치 릴리스와 uv의 개발 도구 그룹을 갱신하고, 에이전트 자산을 다시 생성한다.               |
| `format`  | Ruff, Biome, Tombi로 Python·JSON·TOML과 유지보수 Markdown을 포맷한다.                                        |
| `lint`    | Ruff·ty, Biome·Tombi, GitHub Actions와 Rulesync 생성물을 검사한다.                                           |
| `test`    | 프로젝트의 기본 pytest suite를 실행한다. 예를 들어 `mise run test -- tests/scripts`로 범위를 지정할 수 있다. |

평소 작업을 시작할 때는 `mise run sync`를 사용한다. 환경을 준비한 뒤 `format`, `lint`, `test`를 각각 실행할 수 있다. 태스크는 선언 순서대로 실행되며 실패한 단계 뒤의 명령은 중단된다.

`upgrade`는 기존 버전 범위 안에서 도구 잠금을 갱신한다. 고정 버전 교체는 먼저 해당 선언을 수정한다. 갱신 결과는 잠금 파일과 생성물의 diff를 검토한다. 도구별 버전 범위는 [Tooling](README.md)이 소유한다.

mise는 이 저장소에 선언된 도구에 프로젝트 잠금 파일을 적용한다. 전역 도구는 각 사용자의 mise 설정을 따른다.
