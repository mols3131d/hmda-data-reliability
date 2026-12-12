---
title: "CI Markdown Validation"
description: "변경된 Markdown의 Biome 포맷 제안과 CI 실패 기준을 설명합니다."
categories:
  - software-engineering
tags:
  - ci
  - markdown
---

# CI Markdown Validation

[병합 대상 변경](admission.md)에 포함된 Markdown 중 현재 존재하고 [Biome 설정](../../../biome.jsonc)에서 허용한 파일을 검사한다.

1. `biome format --write`로 일회성 CI 작업 공간에서 포맷한다. 차이는 로그와 단계 요약에 표시한다. 이 차이만으로 병합을 차단하거나 브랜치에 커밋하지 않는다.
1. `docs/**`의 변경 파일은 `biome check`로 다시 검사한다. 포맷 차이가 남거나 명령이 실패하면 CI가 실패한다. 별도의 Markdown 문체나 링크 검사는 수행하지 않는다.

구현은 [CI 스크립트](../../../scripts/ci/run_checks.py)의 `markdown`, 로컬 실행 방법은 [Testing Guide](../testing.md#local-ci-steps)에서 확인한다.
