---
root: true
targets: ["*"]
---

# Project Guidance

작업을 시작할 때 `docs/VISION.md`의 데이터 신뢰·AI 위임 원칙과 `docs/language.md`의 언어 기준을 읽는다. 경로는 저장소 루트 기준이다.

- 환경·도구·패키지 구성은 `DEVELOPMENT.md`, 실행 경계와 도메인 책임은 `docs/ARCHITECTURE.md`, 현재 목표와 인수 기준은 `docs/mvp.md`에서 필요할 때 확인한다.
- 현재 동작의 계약은 `openspec/specs/`, 구현은 소스와 설정, 검증 결과는 같은 리비전의 실행 기록에서 확인한다. 서로 다르면 차이를 밝힌다.
- 코드·테스트·실행 설정을 실질적으로 바꾸면 독립 검토가 가능한 환경에서 별도 검토자에게 기준 리비전, 변경 범위와 검증 결과를 전달한다. 검토만 요청받은 경우 수정하지 않는다. 완료 보고에 미검증 범위와 독립 검토 누락을 명시한다.

이 파일과 하위 `AGENTS.md`는 `.rulesync/rules/`에서 수정하고 `mise exec -- rulesync generate`로 갱신한다.
