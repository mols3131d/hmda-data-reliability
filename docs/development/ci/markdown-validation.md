---
title: "CI Markdown Validation"
description: "변경된 Markdown의 포맷 제안, docs에 적용하는 필수 lint 검사와 브랜치 반영 기준을 설명합니다."
categories:
  - software-engineering
tags:
  - ci
  - markdown
---

# CI Markdown Validation

병합 대상 변경에 포함된 Markdown 중 현재 존재하는 파일에 적용한다. **포맷 수정 제안과 병합을 막는 lint 검사를 분리한다.** 병합 대상 상태는 [Admission Boundary](admission.md)를 따른다.

## Formatting and Lint

| Changed Markdown | Formatting  | Lint                       | Merge Gate                       |
| ---------------- | ----------- | -------------------------- | -------------------------------- |
| `docs/**`        | `rumdl fmt` | 포맷 수정 후 `rumdl check` | 남은 lint 위반은 병합 차단       |
| `docs/**` 밖     | `rumdl fmt` | `rumdl check` 미실행       | Markdown lint로 병합을 막지 않음 |

포맷 수정은 일회성 CI 작업 공간에서 실행한다. 차이는 비차단 수정 제안으로 제공하며 **branch에 반영(write-back)하지 않는다.**

구현은 [`run_checks.py`](../../../scripts/ci/run_checks.py)의 `markdown` 검사, 로컬 실행과 현재 결과 제공 방식은 [Testing Guide](../testing.md#local-ci-steps)에서 확인한다.
