# Offline AI Network Policy

| Scenario                                                                   | Test                                            |
| -------------------------------------------------------------------------- | ----------------------------------------------- |
| 주소 조회·IPv4 연결 시도, skip·xfail 처리, 일반 경로 및 Unix socket 대조   | `test_network_policy_applies_to_ai_test_phases` |
| 기존 두 AI 경로, 조사 경로, 별도 표시한 복합 흐름의 fixture 준비·호출·정리 | `test_moved_ai_and_mixed_flows_stay_offline`    |

모듈 범위 AI fixture가 뒤따르는 일반 항목에서 정리되는 경우는 `test_ai_fixture_cleanup_after_an_ordinary_test`로 확인한다. 일반 항목의 본문과 별도 fixture 정리는 허용하고 AI fixture 정리만 차단한다.

직접 node ID, 주 마커 선택, xdist 실행마다 하위 pytest가 IPv6 연결 직전의 audit event를 발생시킨다. 실제 연결은 하지 않는다. 각 항목은 예외를 처리한 결과와 worker를 별도 파일에 남긴다. 상위 검사는 정확한 차단 예외와 pytest의 단계별 오류·실패 및 진단을 각각 확인한다. 정리 단계에서만 차단된 항목은 본문 통과와 정리 오류가 함께 남는다.

명시적 trace 전송과 기존 provider의 대조는 `test_pytest_opentelemetry.py`에서 확인한다.
