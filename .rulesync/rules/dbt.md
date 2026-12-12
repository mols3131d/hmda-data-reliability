---
root: false
targets: ["*"]
globs: ["dbt/**/*"]
agentsmd:
  subprojectPath: auto
---

# dbt

- `dbt_project.yml`, `models/sources.yml`과 모델 스키마의 설정을 SQL에 중복하지 않는다. 환경별 스키마 이름은 `generate_schema_name` 매크로에서 결정한다.
- YAML로 표현할 수 있는 검증은 선언형 테스트를 우선한다.
- 행 단위, 결측값 의미, 지표 또는 원천 데이터 계약이 바뀌면 해당 OpenSpec 명세와 테스트를 함께 갱신한다.
