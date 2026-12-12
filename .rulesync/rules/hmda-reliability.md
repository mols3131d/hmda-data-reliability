---
root: false
targets: ["*"]
globs: ["src/hmda_reliability/**/*"]
agentsmd:
  subprojectPath: auto
---

# HMDA Reliability

- 패키지를 추가하기 전에 `DEVELOPMENT.md`와 `docs/domains/OVERVIEW.md`에서 기존 담당 영역을 찾는다. 계약이 확장된 경우에만 클라우드·분산 처리·운영 제어 인프라를 도입한다.
- HMDA 원천 수집과 Bronze 적재는 Python, Silver·Gold 변환은 dbt에서 처리한다. dbt 모델의 변환을 Python에 중복 구현하지 않는다.
- 데이터 API에는 호출자가 의존하는 행 단위, 측정 단위, 결측값 의미와 멱등성 중 타입만으로 드러나지 않는 내용을 명시한다.
- Pydantic 계약은 `BaseModel`과 `ConfigDict(extra="forbid", frozen=True)`를 쓴다. 필드 정규화는 `field_validator`, 필드 간 불변 조건은 `model_validator`에서 검증한다.
