---
root: false
targets: ["*"]
globs: ["docs/**/*"]
agentsmd:
  subprojectPath: auto
---

# Documentation

- 작성 원칙과 메타데이터는 `docs/documentation/README.md`를 따른다. 문서를 추가·이동·삭제하거나 제목과 설명을 변경하면 `uv run --no-sync python scripts/generate_docs_indexes.py`로 색인을 갱신한다.
- `docs/domains/`에는 책임, 흐름, 공개 인터페이스와 안전 경계를 설명한다. 세부 요구사항은 해당 OpenSpec 명세에, 기본값과 임계값은 소스나 테스트에 연결한다. 개발 절차는 `docs/development/`, 외부 규격은 `docs/references/`에 둔다.
- `docs/mvp.md` 같은 단계별 문서는 진행 중인 목표와 인수 기준만 다룬다. 단계가 끝나면 장기 지침을 담당 문서에 반영하고 참조를 정리한 뒤 단계 문서를 삭제한다. 이력은 Git과 이슈·PR에서 찾는다.

## Dashboard Policy

`docs/development/dashboard.md`는 사용자가 해당 문서를 요청할 때만 읽고, 갱신 요청이 있을 때만 수정한다. 상태와 검증 결과는 원본과 실행 기록에서 다시 확인한다.
