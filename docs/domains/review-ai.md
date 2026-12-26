---
title: "Reliability AI: Bounded Investigation And Delegation"
description: "사건 snapshot의 도구 조사, 외부 승인 요청의 위임 실행, 실패 근거와 native 평가 경계를 설명합니다."
categories:
  - reliability
  - artificial-intelligence
tags:
  - ai-delegation
  - deterministic-validation
  - evidence-first
  - provenance
---

# Reliability AI: Bounded Investigation And Delegation

**`reliability_ai`는 제한된 근거 조사와 caller가 승인한 복구 요청의 조합을 소유한다.** 결정론적 facts·승인·복구 정책은 Reliability에 남긴다. 현재 입력은 `null_spike`이며 모델의 설명·가설·권고는 truth나 실행 권한이 아니다.

## Scope And Dependencies

| Owner                          | Responsibility                                                          |
| ------------------------------ | ----------------------------------------------------------------------- |
| `reliability`                  | 탐지·초안·exact proposal Approval·stale 검사·복구·재검증·reconciliation |
| `reliability_ai.investigation` | 불변 사건 입력·bounded 도구 조사·구조화 보고·실패 근거                  |
| `reliability_ai.execution`     | Task 제한·복구 요청의 사건 일치·기존 executor 호출·실제 결과 보고       |
| `runtime_ai`                   | Provider-neutral 계약·OpenAI-compatible 전송·timeout·retry              |

Source 의존은 `reliability_ai -> reliability`, `reliability_ai -> runtime_ai`다. Reliability는 AI를 import하지 않고 Runtime은 도메인 판단·Langfuse를 소유하지 않는다. 현재 capability 계약은 [Investigation Spec](../../openspec/specs/reliability-agentic-review/spec.md)과 [Prompt Spec](../../openspec/specs/review-ai-prompt-engineering/spec.md)이 소유한다.

## Investigation

[AgenticReviewInput](../../src/hmda_reliability/reliability_ai/contracts.py)은 Incident·Evidence·Draft의 identity·reference set과 유일한 canonical profile을 검증하고 깊게 복사한다. [Context projection](../../src/hmda_reliability/reliability_ai/context.py)은 초기 자료와 Evidence 도구 결과의 허용 필드·크기·개인 경로 정책을 공유한다. `missing_evidence`와 `unconfirmed_context`는 다르다.

[investigate_incident](../../src/hmda_reliability/reliability_ai/investigation/service.py)는 시작에 읽은 native Prompt를 고정하고 모델의 종료 또는 도구 선택을 따른다. 고정 호출 순서는 없다. Caller의 allowlist, 호출 수·누적 prompt bytes·시간 예산을 매 호출 전에 적용한다. 동기 호출이나 원격 추론의 강제 취소는 보장하지 않는다.

| Default Tool            | Observed Scope                                                                                   |
| ----------------------- | ------------------------------------------------------------------------------------------------ |
| `get_incident_evidence` | 제공된 catalog의 Evidence를 bounded projection으로 조회                                          |
| `compare_profiles`      | 사건 snapshot의 canonical column과 실제 baseline/current/delta·출처 조회                         |
| `inspect_dbt_impact`    | trusted caller가 지정한 pair만 shared reader lock에서 분석; current projection ID·관측 시각 기록 |

Profile 도구는 live profiling이 아니다. Dbt의 current 관측은 과거 사건 snapshot을 대체하지 않는다. 빈 downstream은 미해결 asset과 leaf를 구별하지 못하므로 no-impact로 확정하지 않는다. 모델은 SQL·임의 파일·다른 target·mutation·Approval을 요청할 수 없다.

결과의 canonical facts는 입력에서 유지하고 모델은 findings·hypotheses·uncertainties를 작성한다. `completed`는 유효한 최종 구조와 필수 로컬 저장만 뜻한다. 설명의 사실성·한국어 준수·효용은 별도 평가 대상이다. 실패 상태와 이미 회수한 partial 기록을 성공으로 바꾸거나 재생성으로 감추지 않는다.

### Turn And Failure Boundaries

1. `investigate_incident`에서 초기 Prompt를 가져오지 못하면 `prompt_unavailable`로 끝난다. 모델은 호출하지 않는다.
2. 같은 파일의 `run_investigation`이 대화 이력과 이미 실행한 도구·인자 조합을 관리한다. 모델 응답마다 [InvestigationRun](../../src/hmda_reliability/reliability_ai/investigation/records.py)이 원문과 호출 자료를 저장한다. 저장이 끝나야 응답을 관측에 전달하고, 남은 시간과 허용 범위 안에서 중복되지 않은 도구를 실행한다.
3. 도구 요청이 없으면 최종 보고를 검증한다. `InvestigationRun.finish`가 기한 안에 manifest를 게시해야 `completed`를 반환한다. 게시 도중 만료되면 만료 상태를 기록한다. 게시 자체가 실패하면 최종 보고 필드와 manifest 경로를 비우고 앞서 저장한 경로를 반환한다.
4. [Observations](../../src/hmda_reliability/reliability_ai/investigation/observations.py)는 선택적 관측 오류를 별도로 남긴다. 조사와 Dataset 실험은 같은 함수로 원격 출력을 만든다. 빈 본문을 포함해 원문이나 도구 호출 자료를 저장하지 못한 턴은 최종 manifest의 성공 여부와 무관하게 원격 결과에서 제외한다. 이전 턴의 보존된 근거와 응답 없이 끝난 전송 오류의 메타데이터는 유지한다.

### Offline Replay

[합성 조사 기록과 재생](../../src/hmda_reliability/reliability_ai/investigation/replay.py)은 `null-spike-zero-baseline@v1` 한 건만 지원한다. 일반 조사와 위임 실행은 이 기록기를 켜지 않는다. 쓰기를 중단하려면 `record_null_spike` 호출을 중단한다. [기록 읽기](../../src/hmda_reliability/reliability_ai/investigation/journal.py)의 `load_journal`은 무버전 manifest의 결과도 복원하며 기록 안의 과거 파일 경로를 열지 않는다.

1. `record_null_spike`에 새 비공개 디렉터리, 코드 리비전, [합성 대역](../../src/hmda_reliability/reliability_ai/investigation/synthetic.py)의 고정 dbt 파일 쌍과 시나리오를 전달한다. 실제 모델과 원격 Prompt를 사용하지 않는다. 사건 프로필과 조사 당시 dbt 관측을 분리해 저장한다.
2. 전송 직전부터 응답·실패와 가상 대기를 순서대로 기록한다. 필수 저장 실패는 `JournalError`로 중단하며 남은 파일을 덮어쓰지 않는다. 시작만 남은 시도는 전송 여부를 알 수 없어 재호출하지 않는다.
3. 반환된 manifest 경로를 `replay_investigation`에 전달한다. 기록한 시각과 외부 입력만 공급하여 같은 조사 루프와 adapter의 재시도 및 게시 판정을 격리한 임시 저장소에서 다시 계산한다. 현재 도구·승인·복구에는 접근하지 않는다. 다른 기대 기록을 대조할 때는 `expected`를 지정한다.

`replayed`는 원래의 실패까지 일치한다는 의미다. `diverged`는 최초로 어긋난 지점을, `unreplayable`은 구형 기록·누락·손상·미확정 등 검증할 수 없는 이유를 돌려준다. 파일 digest는 로컬 기록 사이의 불일치를 찾는 수단이다. 저장소 접근 권한은 신뢰할 수 있는 호출자에게만 부여한다. [저장 뒤 기한 대조와 실패 사례](../../tests/reliability_ai/test_investigation_replay.py)를 참고한다.

## Delegated Execution

[execute_delegated_task](../../src/hmda_reliability/reliability_ai/execution/service.py)는 결측 급증(`null_spike`) 조사와 승인된 파티션 백필을 연결한다. 사건과 프로필 요청은 논리 자산명(`asset_name`)으로, 백필 제안·실행 요청·프로필 요청은 물리 테이블명(`table_name`)으로 대조한다. 재검증할 열을 지정할 때는 사건 대상 열을 포함해야 한다. 빈 목록은 전체 열을 측정한다.

사건, 대상, 파티션, 스냅샷 참조가 충돌하거나 허용되지 않은 실행을 요청하면 조사 전에 차단한다. 테이블 스키마 복구는 [별도 복구 절차](reliability.md)를 사용한다.

조사에는 작업과 호출자가 모두 허용한 도구와 더 작은 예산을 적용한다. 조사 결과가 `completed`가 아니면 승인 요청이 있어도 `failed` 보고로 끝나며 실행 영수증은 없다. 별도 승인으로 [복구 API](../../src/hmda_reliability/reliability/remediation/__init__.py)를 직접 호출하면 해당 API가 승인과 대상 상태를 확인하고 재검증 결과를 반환한다. 이때 실패한 위임 보고는 바뀌지 않는다.

조사를 마치고 외부 실행 요청이 없으면 표준 결측 급증 초안은 제안 없이 `completed`로 보고한다. 초안에 승인이 필요한 백필 제안이 있으면 `ActionProposal`을 담아 `awaiting_approval`로 보고한다. 두 경우 모두 데이터 변경이나 실행 영수증은 없다.

`TaskEnvelope`와 `ActionProposal`에는 승인 권한이 없다. 호출자가 제공한 `ApprovedBackfillRequest`는 복구 API에서 승인을 검증한 뒤 실행한다. [ReportEnvelope](../../src/hmda_reliability/reliability_ai/execution/contracts.py)는 원래 작업, 조사 결과, 제안, 실행 영수증과 차단·미확인 사항을 구분한다. 영수증에는 복구 API가 보고한 변경 상태와 재검증 결과, 후속 조치를 보존한다.

## Provenance And Evaluation

Runtime의 exact UTF-8 본문과 호출 자료는 파싱·원격 output·완료 판정 전에 private create-only 저장한다. 호출 자료 경로는 turn에 연결해 이후 manifest 실패에도 회수할 수 있다. 저장 실패 결과는 완성 보고 대신 실패와 partial 근거를 유지하며, 미보존 호출 자료를 원격 output에 포함하지 않는다. Manifest는 canonical input·revision·실제 Prompt name/version·compiled 메시지/digest·설정·turn·usage·도구·결과를 연결한다. Trusted artifact 경로는 로컬에만 남긴다. 별도 observation record는 core 저장 뒤 발생한 SDK 오류도 기록한다.

Native generation과 tool은 실제 호출 구간에 생성되고 같은 조사 아래 sibling이다. 허가된 합성 사례만 정제된 system·history·tool IO를 원격에 보낸다. Metadata에는 본문·credential·provider 예외·개인 경로를 자동 캡처하지 않는다. 관측 장애는 모델 재호출이나 core 결과 변경의 이유가 아니다.

[명시적 setup](../../src/hmda_reliability/reliability_ai/evaluation/setup.py)과 [반복 Dataset task](../../src/hmda_reliability/reliability_ai/evaluation/experiment.py)는 분리한다. API·위임·CLI는 같은 investigation 경로를 쓴다. Offline 통과·SDK 반환·원격 재조회·사람 평가는 각각 다른 근거다. 등록·실험·실패 해석과 다섯 기준의 사람 평가는 [Evaluation Guide](../development/review-ai-evaluation.md)를 따른다.

## Change And Verification

[공개 API](../../src/hmda_reliability/reliability_ai/__init__.py)에서 입력·조사·Task·보고 계약을 찾을 수 있다. 공유 입력·오류·상태 의미를 바꾸면 해당 생산자와 소비자를 함께 확인한다.

- 조사 시작과 도구 선택은 [입력과 Prompt](../../tests/reliability_ai/test_investigation_agent.py), [도구 계약](../../tests/reliability_ai/test_investigation_tools.py), [호출과 중복 판정](../../tests/reliability_ai/test_investigation_dispatch.py)에서 확인한다.
- 조사 중단과 완료는 [예산](../../tests/reliability_ai/test_investigation_budget.py), [원문 보존](../../tests/reliability_ai/test_investigation_retention.py), [결과 검증](../../tests/reliability_ai/test_investigation_finalization.py)에서 확인한다.
- 외부 연동 경계는 [관측 순서](../../tests/reliability_ai/test_investigation_observations.py), [관측 실패 대조](../../tests/reliability_ai/test_investigation_observation_failures.py), [위임과 독립 복구](../../tests/reliability_ai/test_execution_service.py), [실험](../../tests/reliability_ai/test_experiment_runner.py)에서 확인한다.

도구 의미 변경은 context·registry, 호출 lifecycle 변경은 investigation, 복구 조합 변경은 execution이 소유한다. 같은 service나 공유 계약을 함께 바꾸는 작업은 독립 변경으로 가정하지 않는다. Package 분리·개별 green은 연결 검증이나 개발 협업 비용 감소의 증거를 대신하지 않는다.
