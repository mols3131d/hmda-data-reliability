# Incident Lifecycle Artifact Access

[생애주기 테스트](test_incident_lifecycle.py)는 임시 DuckDB의 네 행을 관측한다. 기준 행 수만 늘리면 행 수 감소가, 기준의 대출 금액 결측률도 0으로 낮추면 결측 급증이 함께 탐지된다.

## Reader Scope

- `test_lifecycle_skips_impact_when_no_incident`는 같은 관측값을 기준으로 사용한다. 산출물 디렉터리가 없어도 행 수와 빈 결과가 반환돼야 한다. 산출물이 이미 있을 때는 파일 열기 시도가 없어야 하며 잠금 파일의 내용도 보존돼야 한다.
- `test_lifecycle_uses_one_shared_lock`은 단일·복수 사고에서 실제 공유 잠금 획득과 해제를 한 쌍만 관찰한다. `test_lifecycle_analyzes_all_detections_in_order`는 사고·근거·영향·조치 순서와 중복 제거를 확인한다.
- `test_lifecycle_blocks_promotion_through_projection_read`는 계통 분석과 투영 식별자 계산을 위해 파일을 열 때 별도 핸들로 다른 산출물 쌍의 승격을 시도한다. 배타 잠금만 비차단으로 요청해 운영체제의 경합 거부를 확인한다. 결과는 이전 계통과 식별자를 유지하고 생애주기가 끝나면 같은 후보의 승격에 성공해야 한다.

## Failures

- `test_lifecycle_translates_reader_lock_failure`는 최초 읽기 핸들의 잠금 획득과 해제에 각각 실패를 주입한다. 두 경우 모두 `DataOperationError`에 디렉터리와 원인 예외가 남아야 한다.
- `test_lifecycle_preserves_impact_failure_when_unlock_fails`는 실행 결과 파일 누락과 해제 오류가 겹쳐도 최초의 `ImpactAnalysisError`가 유지되는지 확인한다.
- `test_lifecycle_preserves_projection_read_error_context`는 투영 식별자를 계산할 때 파일을 읽지 못하면 해당 경로와 읽기 오류가 보존되는지 확인한다.

[분석기 단독 호출](../reliability/test_impact_analysis.py)은 `test_standalone_analyzer_holds_shared_lock_during_manifest_read`에서 다른 읽기 요청은 허용하고 쓰기 요청은 차단하는지 확인한다. `test_standalone_analyzer_translates_reader_lock_failure`는 잠금 획득·해제 실패 시 `ImpactAnalysisError`와 원인 예외를 확인한다.
