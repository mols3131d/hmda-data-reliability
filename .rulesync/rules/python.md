---
root: false
targets: [copilot, copilotcli, antigravity-ide, antigravity-cli]
description: "Python 소스의 패키지 경계, 타입, 자원·예외 처리와 문서화 지침"
globs: ["src/**/*.py"]
copilot:
  name: Python
---

# Python

- 공개 경로에서 명시적으로 가져오고 `__init__.py`에는 의도한 API만 노출한다.
- 공개 인터페이스와 추론하기 어려운 값에는 정확한 타입을 쓴다. `Any`는 타입이 없는 외부 연동 지점에 한정한다.
- 경로에는 `pathlib.Path`, 해제해야 할 자원에는 컨텍스트 관리자를 쓴다. 변경 가능한 기본 인자와 숨은 모듈 상태를 피한다.
- 처리할 예외만 잡고 변환할 때 원인을 보존한다. 실패를 조용히 무시하지 않는다.
- 공개 API나 이해하기 어려운 함수는 이름과 타입에 드러나지 않는 호출 조건, 예외, 부수 효과와 순서만 docstring에 설명한다.
