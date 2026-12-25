# Dataset Output After Storage Failure

[원문 보존 계약](../../openspec/specs/reliability-agentic-review/spec.md#requirement-local-provider-response-retention)은 조사 관측과 Dataset 실험의 반환값 양쪽에 적용한다. `test_dataset_task_publishes_only_retained_responses`는 합성 항목과 대역 전송으로 실제 조사 흐름을 실행한다. 첫 응답과 도구 실행까지는 성공하고 두 번째 턴에서 다음 조건을 바꾼다.

| 두 번째 턴                           | 조사와 실험에 남는 결과                          |
| ------------------------------------ | ------------------------------------------------ |
| 일반 또는 빈 본문 저장 실패          | 첫 응답과 첫 도구 결과만 남는다.                 |
| 도구 요청 저장 실패                  | 두 번째 원문은 저장됐어도 그 턴 전체를 제외한다. |
| 위 실패 중 최종 manifest도 저장 실패 | 오류 코드가 바뀌어도 미보존 턴은 제외한다.       |
| 응답 없는 전송 오류                  | 전송 오류와 시도 횟수를 남긴다.                  |
| 저장한 빈 본문                       | 최종 JSON 검증에 실패해도 해당 턴을 남긴다.      |

필수 자료를 저장하지 못하면 후속 도구 호출이 없어야 한다. 두 출력의 일치 여부와 함께 남아야 할 턴의 개수와 내용을 직접 확인한다. 로컬 원문과 진단용 턴은 [원문 보존 테스트](test_investigation_retention.py)에서 확인한다.
