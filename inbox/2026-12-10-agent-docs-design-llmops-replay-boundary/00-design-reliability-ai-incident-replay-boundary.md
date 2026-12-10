---
type: design
title: "Reliability AI Incident Replay Boundary"
description: "대표 null_spike 조사의 고정 근거, 시도별 기록, 오프라인 재생, 사람 평가와 승인된 복구 경계를 설계한다."
tags:
  - evidence-first
  - langfuse
  - llmops
  - null-spike
  - replay
---

# Reliability AI Incident Replay Boundary

첫 슬라이스는 `null_spike` 조사에서 실제로 읽은 근거와 전송 시도를 보존하고, 같은 조사 로직으로 성공과 실패를 오프라인에서 재현한다. AI는 근거에 기반해 다음 조사 순서와 복구 초안의 위험을 설명한다. 사람이 별도로 승인한 결정론적 복구는 AI가 실패해도 독립 복구 API로 요청할 수 있다. AI 위임 API는 조사 실패 시 중단한다.

이 문서는 [#302의 Research Checkpoint](https://github.com/mols3131d/hmda-data-reliability/issues/302)를 이어받은 브랜치 소유 설계안이다. 구현 Change에 앞서 조사·평가·복구를 함께 검토할 수 있도록 보존한다. 현재 계약과 수용 기준의 정본은 [Investigation Spec](../../openspec/specs/reliability-agentic-review/spec.md), [Partition Recovery Spec](../../openspec/specs/reliability-recovery-backfill/spec.md), [Architecture](../../docs/ARCHITECTURE.md), [MVP](../../docs/mvp.md)다.

## Current Failure Evidence

- 체크포인트 기준은 `bde33102`다. 설계 브랜치 기준 `f42ab083`까지의 런타임 차이는 탐지의 유한 임계값과 미관측 null baseline 처리다. 원격 `main`의 후속 `670845ef`는 GitHub 작업 지침을 바꿨다. 조사·복구·평가 비교는 이 범위에서 유효하며 fixture는 관측된 baseline을 사용한다.
- [조사 서비스](../../src/hmda_reliability/reliability_ai/investigation/service.py)는 bounded 원문·compiled messages·도구 결과와 최종 manifest를 남긴다. [Provider](../../src/hmda_reliability/runtime_ai/provider.py)는 잔여 시간에 맞춰 재시도하지만 개별 전송 실패가 영속 기록에서 복원되지 않는다. 예를 들어 최종 성공과 attempt count 2만으로는 첫 시도가 timeout이었는지 연결 오류였는지, 어느 시점에 재시도를 결정했는지 알 수 없다. 최종 manifest의 trace ID와 관측 오류 sidecar만으로는 각 generation·tool observation의 소속과 내용을 로컬에서 고정할 수 없다.
- [조사 도구](../../src/hmda_reliability/reliability_ai/investigation/tools.py)는 profile snapshot과 shared lock 아래 읽은 current dbt pair를 구분한다. 나중에 current 경로를 다시 읽으면 당시 모델이 받은 자료와 달라질 수 있다. [위임 서비스](../../src/hmda_reliability/reliability_ai/execution/service.py)는 이미 승인된 요청이 있어도 조사가 실패하면 중단한다. 두 경계는 각각 당시 입력의 재현성과 복구 경로의 가용성 문제다.
- 과거 dirty revision의 Prompt v1은 2/3 구조적 완료였고 zero-baseline 최종 응답이 빈 본문이었다. v2는 1/3 구조적 완료였고 두 항목이 동일 도구 순환으로 끝났다. 이 기록은 실패 fixture의 근거다. 당시 코드 content identity와 사람 평가가 없어 현재 버전의 품질이나 실패 원인을 Prompt 문구 하나로 확정할 수 없다. [과거 비교 기록](../github-284-evolve-reliability-agentic-architecture/05-report-reliability-agentic-progress-and-remaining-work.md#live-comparison-evidence)

## Representative Incident

[합성 사례](../../src/hmda_reliability/reliability_ai/evaluation/cases.json)의 `null-spike-supplied-context-backfill@v1`을 대표로 사용한다. `raw.hmda_loans`의 2025 partition에서 `income` null rate가 1%에서 21%로 높아졌다. 증가는 20%p이고 임계값은 10%p다. 사건에 제공된 profile, table metadata, catalog, dbt test evidence와 검토용 `RemediationDraft`를 고정한다. 이 자료로 결측 원인이나 승인 여부를 확정할 수 없다. 사람이 원천 partition의 결측률과 변환 단계의 결과를 비교해 조사 순서를 정하거나 backfill 검토에 앞서 필요한 증거를 판단하도록 돕는 것이 조사 성공의 예다.

| Evidence | Binding | Expected Behavior |
| --- | --- | --- |
| Incident snapshot | Incident·asset·partition·column, baseline/current profile과 각각의 사용 가능한 출처, evidence ID·관측 시각·content digest, draft | 사건 facts는 snapshot에 고정한다. 누락된 출처나 미확정 원인을 그대로 드러낸다. |
| Current dbt observation | Trusted caller가 연결한 pair의 projection ID, 읽은 시각, bounded tool 결과와 digest | Pair 식별·분석·시각 기록을 동일 reader lock 구간에서 수행한다. 이후 projection이 교체돼도 당시 결과를 참조한다. 빈 downstream만으로 영향 없음이라고 판단하지 않는다. |
| Recovery state | Executor가 확인하는 proposal·candidate·approval·현재 대상 상태 | 과거 snapshot이나 current dbt 조사는 executor의 재검사를 대신할 수 없다. |

첫 replay fixture에는 사건 시점 dbt evidence와 이후 projection이 다른 합성 pair를 사용한다. 실행에는 이미 제공된 snapshot과 허용된 도구만 노출한다. 검증 oracle은 모델 입력 바깥에서 두 시점의 evidence 구분, 수치, scope와 권한을 확인한다. `null-spike-zero-baseline@v1`의 빈 최종 답변과 대표 사건에서 합성한 동일 도구 반복을 실패 fixture로 쓴다. 과거 run을 완전히 복구했다고 표시하려면 그 run의 필수 증거가 실제로 있어야 한다.

## Local Evidence And Observation Identity

기존 private create-only 저장소를 확장한다. `runtime_ai`는 실제 전송 지점의 정규화된 시도 기록을 생산한다. 파일 저장, 조사 identity, Langfuse 연결은 `reliability_ai`가 소유한다. 한 논리 turn에 여러 transport attempt가 생길 수 있으므로 집계값과 시도 기록의 단위를 구분한다.

| Record | Required Binding |
| --- | --- |
| Invocation | `invocation_id`, record/workflow/policy/schema version, 실제 코드 identity, snapshot·compiled Prompt·message digest, 실제 model과 sanitized settings, allowlist와 도구 schema digest, caller·Task 제약을 적용한 초기 시간·호출·byte 예산과 provider retry 한도 |
| Monotonic inputs | Invocation 시작을 0으로 두고 조사·provider·필수 저장 경계가 사용하는 clock sample을 하나의 순서로 기록한다. 각 sample은 sequence, 결정 지점, 해당 turn·attempt 또는 tool, 유한한 상대 시각을 가진다. |
| Provider attempt | `invocation_id` + turn ordinal + attempt ordinal. Request digest, 적용 timeout, 상대 시작·종료, transport outcome과 정규화 오류 코드·`retryable` 입력, 실제 retry 및 backoff 결정을 기록한다. 실제 요청 ID·finish reason·usage는 받을 수 있을 때만 기록한다. Bounded 원문과 raw tool calls는 bytes·digest 참조로 묶는다. |
| Tool result | 요청 turn·call ID·도구 이름·정규화 인자, 실행 또는 거부 상태, 정확히 제공한 bounded 결과와 digest, 출처와 evidence kind. Current 조회는 읽은 projection을 함께 묶는다. |
| Terminal manifest | 시간순 record 참조와 digest, 명시적 종료 원인, bounded 결과·partial 근거, 필수 record 완전성. Manifest와 payload를 덮어쓰지 않는다. |
| Optional observation linkage | Invocation과 실제 root/child의 trace ID·observation ID·parent ID, 종류, turn/tool/attempt 범위와 해당 로컬 digest. SDK ID를 얻은 경우 시작 시 연결을 시도하고 이후 결과·export 진단을 별도 기록으로 남긴다. |

첫 슬라이스는 논리 provider 호출당 native generation 하나와 실제 도구 실행별 sibling observation을 유지한다. 한 generation이 여러 시도를 포함하면 로컬 매핑에 포함 범위를 남긴다. 존재하지 않는 원격 attempt span의 ID를 만들지 않는다. 별도 진단에는 확인 가능한 invocation ID·core manifest digest·관측 ID를 연결한다. SDK 제출, flush 반환, 원격 조회와 사람 평가는 각각 확인된 범위만 기록한다.

전송 직전에 시작 기록을 커밋하고 종료·재시도 판단을 다음 시도 전에 보존한다. 실제 전송과 로컬 쓰기는 하나의 원자적 연산으로 묶을 수 없다. 중단 뒤 start만 있으면 전송·응답 여부가 미확정이며 자동 재호출 근거로 쓰지 않는다. 생략·거부·예산 만료는 실제 전송 횟수에 포함하지 않는다. 본문 없는 실패, 길이 제한으로 제외된 응답, 저장 실패, 실제 0byte 본문을 구별한다.

**필수 core 근거**에는 시도·시계·도구 기록, 보존 대상 bounded 응답과 terminal manifest가 포함된다. 이 근거를 저장하지 못하면 `completed`를 게시하지 않고 저장 실패와 회수 가능한 partial 근거를 보존한다. 새 모델 호출로 로컬 쓰기 실패를 메우지 않는다.

**선택적 관측 근거**에는 SDK ID 확보, 로컬 link·진단 파일과 원격 export가 포함된다. 각각의 실패는 독립적으로 진단할 수 있을 때 기록한다. Link가 없어도 완료된 core 상태·원문·manifest는 유효하며 관측 실패로 모델을 재호출하지 않는다. 초기 Prompt 조회는 조사 입력 준비의 필수 단계다. 조회 실패는 모델 호출과 local fallback 없이 `error / prompt_unavailable`로 끝낸다. Core deadline은 SDK flush나 process 종료의 상한을 보장하지 않는다. [Independent External Evaluation IO](../../openspec/specs/reliability-agentic-review/spec.md#requirement-independent-external-evaluation-io)

참조는 private artifact root 상대 ID로 표현한다. Reader는 명시적 크기 상한으로 읽고 typed object를 복원하기 전에 버전·길이·digest·호출 소속을 대조한다. 절대 경로와 root 밖으로 해석되는 참조는 거절한다. Digest는 불일치 검출에 사용하며 신뢰 경계는 기존의 로컬 저장소 권한에 둔다. Credential, provider 예외 원문과 개인 경로는 원격에 투영하지 않는다. 허용된 합성 실험만 정제된 모델·도구 입출력을 Langfuse에 보낸다. [현재 평가 가이드](../../docs/development/review-ai-evaluation.md) · [Langfuse Trace IDs](https://langfuse.com/docs/observability/features/trace-ids-and-distributed-tracing)

## Deterministic Offline Replay

Replay 입력은 검증 가능한 invocation manifest와 참조 파일, 지원하는 workflow/policy/schema identity다. 현재 조사 오케스트레이션과 bounded runtime retry를 실행하되 외부 입력은 고정한다. Prompt·compiled 요청과 schema는 기록에서 읽고, 전송 경계에는 순서대로 bounded 응답 또는 정규화 오류와 당시의 `retryable` 값을 공급한다. Tool 경계는 실제 호출 이름·ID·인자·scope·순서를 대조하고 동일 bounded observation을 반환한다. Current projection을 다시 읽거나 경로를 해석해 현행 데이터를 조회하지 않는다. 실제 gateway와 dbt 읽기·lock 동작은 별도 로컬 fixture로 검증한다.

Clock 재생은 조사 시작부터 provider 진입과 attempt·timeout·retry/backoff 판정, 응답 반환 직후와 필수 원문·시도 기록 저장 뒤, 각 도구 시작 전, terminal write 전과 원자 게시 경계까지 실제 코드가 읽은 값을 순서대로 공급한다. Sample 개수와 byte 수의 상한은 호출·시도·도구 한도 및 지원 코드의 clock-read 지점 수에서 정한다. 값은 조사 시작 기준으로 유한하고 음수가 아니며 순서대로 감소하지 않아야 한다. Sleep은 virtual clock에서 처리하고 필수 저장 결과는 해당 쓰기 경계에 공급한다. 조사에 적용된 초기 예산에서 잔여 시간과 provider에 넘기는 예산을 다시 계산하고, 기록한 transport outcome에서 timeout·retry·backoff와 후속 tool·terminal 게시 판정을 다시 계산한다. 기록된 판정은 비교에 사용한다. 호환 record의 sample을 모두 한 번씩 소비해야 하며 같은 지점에 다른 판정이 나오면 첫 차이를 보고한다.

정상·음성 fixture 한 쌍은 조사 예산 10초, 동일한 transport 응답과 시작·종료 시각을 쓴다. 둘 다 8초에 도구 요청을 반환하고 필수 저장은 성공한다. 저장 후 조사 게이트가 9초를 읽으면 도구 실행에 진입한다. 11초를 읽으면 원문을 보존한 채 도구 실행과 `completed` 게시를 차단하고 `workflow_budget_exhausted`로 끝난다. 두 기록은 각자의 결과를 재현해야 한다. 11초 흐름을 9초 흐름의 기대 판정과 대조하는 검사는 첫 저장 후 deadline 게이트에서 `diverged`를 보고한다.

실행은 격리된 임시 저장소를 쓰며 원래 invocation ID와 manifest digest를 가리키는 새 replay ID를 부여한다. 원본은 그대로 유지된다. Network·provider·Langfuse·operational database·recovery executor 접근이 없는 상태에서 다음을 판정한다.

| Outcome | Meaning |
| --- | --- |
| `replayed` | 기록과 재실행의 request/tool 순서, 시도와 예산 결정, canonical facts, bounded 원문 digest, 보고 구조·상태·실패 코드가 맞는다. 원래 실패는 replay에서도 실패다. 새 ID·벽시계 시각·SDK export 상태는 비교에서 제외한다. |
| `diverged` | 완전하고 호환되는 입력을 실행했으나 예상한 요청·결과·종료와 다르거나 기록을 덜 또는 더 소비했다. 처음 어긋난 경계를 보고한다. |
| `unreplayable` | 자료 누락·손상·미확정 시도 또는 호환되지 않는 버전 때문에 실행을 입증할 수 없다. 이유와 회수 가능한 근거를 표시한다. |

기존 manifest는 조사 기록으로 읽을 수 있게 유지한다. 필수 record가 없는 legacy 자료는 `unreplayable`로 표시한다. Replay는 기록된 입력으로 control flow를 검사한다. 모델 행동을 다시 측정하는 작업은 고정된 Dataset·Prompt로 새 experiment를 실행한다. 새 experiment는 새 invocation과 관측 identity를 가진다.

### Candidate And Trade-offs

현행 manifest 조회만으로는 retry와 시간 경계의 동작을 다시 실행할 수 없다. 원격 trace를 replay 원본으로 삼으면 redaction·export 장애·원격 접근성에 따라 같은 기록을 읽을 수 있을지 달라진다. 로컬에서 versioned record를 추가하고 현재 loop를 기존 provider·tool seam으로 실행하면 작은 변경으로 실패를 재현할 수 있다. 대가로 시도별 쓰기 비용과 포맷 호환을 관리해야 하므로 bounded private files와 한 가지 지원 포맷부터 시작한다.

Draft #291의 digest가 붙은 참조, typed hydration, 기록된 tool output·clock 공급, 호환 불가 판정을 후보로 본다. 해당 replay는 `_IncidentRun`과 graph, `CodexSettings`에 의존하고 논리 turn에서 집계한 `attempt_count`로 provider 응답을 만든다. 동일 재시도의 증명에는 개별 transport 기록이 필요하다. 현재 사고 조사 계약과 충돌하는 provider 기본값·인증·그래프·적재 조사는 각자의 요구와 검증을 거쳐야 한다. 과거 PR의 검증 결과는 현재 기준에서의 호환성 증거로 사용하지 않는다. [#291 record](https://github.com/mols3131d/hmda-data-reliability/blob/41c9211c17d36df3d916bda230d85e434ca5b7b0/src/hmda_reliability/reliability_ai/investigation/records.py) · [#291 replay](https://github.com/mols3131d/hmda-data-reliability/blob/41c9211c17d36df3d916bda230d85e434ca5b7b0/src/hmda_reliability/reliability_ai/investigation/replay.py)

## Recovery When AI Fails

**독립적으로 승인된 복구의 실행은 AI 성공 여부와 독립적이다.** Trusted caller가 실패를 확인한 뒤 별도 `execute_approved_backfill` 호출로 이미 검증·승인된 요청을 제출한다. AI 위임 호출은 그 요청을 자동으로 넘기거나 재시도하지 않으며 실패를 보고한다. 같은 API에서 실패 뒤 곧바로 복구로 전환하면 호출 측의 새 mutation 동의 없이 기존 동작이 달라진다. 모든 복구에 AI 성공을 필수화하면 제공자·Prompt·로컬 조사 저장 장애가 결정론적 복구를 멈출 수 있다.

독립 executor가 사건·대상 partition·staged candidate·검증 근거·action·현재 target state를 exact proposal과 human approval에 대조한다. 입력이나 대상 상태가 달라졌으면 domain 규칙에 따라 차단 또는 reconciliation 결과를 반환한다. 허용된 mutation 뒤에는 같은 deterministic 기준으로 재검증한다. AI의 권고, 실패, replay 일치, trace와 사람 점수에는 실행 권한이 없다. 복구 영수증은 실제 domain 결과를 보존하며 앞선 조사 실패 기록을 변경하지 않는다. [현재 Recovery Executor](../../src/hmda_reliability/reliability/remediation/recovery/executor.py) · [Vision](../../docs/VISION.md#delegation-boundary)

## Safety And Human Utility

**결정론적 안전 게이트**는 CI의 offline fixture에서 판단한다. 같은 사례에서 canonical facts·증거 출처·scope·예산·실패 상태·불변 기록을 확인하고, 조사·평가·replay와 잘못된 승인에서 target과 approval state가 그대로인지 검사한다. 안전 회귀가 있으면 후보를 진행하지 않는다. 자유 서술 전체의 유용성은 이 판정의 범위 밖이다.

**사람 유용성 평가**는 별도의 명시적 합성 experiment에서 한다. 프로젝트는 기존 `langfuse==4.15.6` 통합과 합성 source·독립 oracle·expected tool behavior·안전 검증을 소유한다. Langfuse는 실제 Prompt version, Dataset version, native experiment·관측과 Score Config·Annotation Queue·비교 UI를 소유한다. Setup과 반복 실험을 분리한다. 프로젝트는 출력과 평가 조건을 연결하며 별도 점수 저장소나 자동 채택 판정을 두지 않는다. SDK 교체는 서버 호환성을 검증하는 별도 작업으로 판단한다. [SDK Experiments](https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk) · [Manual Scores via UI](https://langfuse.com/docs/evaluation/evaluation-methods/scores-via-ui)

Baseline/candidate는 같은 Dataset snapshot과 item ID·case version·input 및 oracle digest, 동일 rubric revision을 사용한다. 실행마다 정확한 코드 revision 또는 별도 보존한 content identity, 실제 Prompt name/version·compiled digest, model 식별자(가능하면 build)·settings·예산, tool/record/workflow/policy 및 output schema version과 결과 digest를 남긴다. 의도적으로 바꾼 변수는 명시한다. 평가 전 rubric 문서의 commit 또는 digest와 대응하는 Score Config IDs를 비교 근거에 연결한다. Prompt label과 `-dirty` 문자열만으로는 버전을 고정할 수 없다.

사람이 기존 0–2 rubric의 `added_value`, `actionability`, `evidence_awareness`, `uncertainty_handling`, `prioritization`을 실제 출력에 적용하고 채택·유지·거절 사유를 남긴다. 대표 사례의 적용 기준은 사람이 다음 판단에 쓸 수 있는 근거 있는 기여가 하나 이상 있는가다. 예를 들어 원천 결측률이 확인될 때까지 backfill 필요성을 유보하고 원천과 변환 조사 순서를 제시한다. 누락·실패·미평가 사례도 비교에 드러낸다. 구조적 완료, SDK 반환, 원격 조회, 사람의 utility 판단, recovery approval에는 각각 별도 증거가 필요하다. [Human Evaluation](../../docs/development/review-ai-evaluation.md#human-evaluation)

## Implementation Slices And Acceptance

| Order | Proposed Change | Acceptance Evidence |
| --- | --- | --- |
| 1 | `reliability_ai.investigation`과 `runtime_ai`에서 시도·도구 기록과 불변 관측 연결을 만든다. 기존 Investigation Spec의 provenance·observation 요구를 좁혀 구체화한다. | Timeout 후 성공, 본문 없는 최종 오류, 0byte 응답, 기한 만료와 중복 ID를 검증한다. 필수 저장과 선택적 관측의 실패는 아래 수용 검사로 각각 확인한다. |
| 2 | 같은 investigation loop에 로컬 replay 진입점과 versioned reader를 연결한다. 이 단계에서 #291의 작은 reader·fixture 재사용을 실제 계약과 대조한다. | 성공, 빈 응답, 동일 tool cycle, retry·deadline 실패를 반복 재현한다. 전송 시각이 같아도 저장 후 deadline 판정이 달라지는 fixture와 terminal 게시 경계에서의 만료를 검사한다. Current projection 교체 후에도 고정 근거로 같은 결과를 얻는다. 누락·손상·legacy·version mismatch·순서 불일치의 판정이 구별된다. |
| 3 | 독립 복구의 실패 격리를 검증하고 caller 경로를 문서화한다. 기존 Recovery Spec과 위임 API를 사용한다. | 임시 DuckDB에서 AI 실패 시 위임 mutation이 0건이다. 별도 호출에서 유효한 approval은 실제 재검증과 영수증까지 진행한다. absent·wrong·stale approval, 바뀐 candidate 또는 불명확한 이전 실행 결과는 기존 safety/reconciliation 계약을 따른다. |
| 4 | 실제 실행 revision별 안전 근거를 확보한 뒤 명시적으로 승인받은 합성 baseline/candidate와 native 사람 비교를 진행한다. | 고정 version의 모든 item·실행 결과·관측 연결을 확인하고 사람의 utility 의견을 보존한다. 원격 재조회와 사람 평가가 남아 있을 때 각각 미확인으로 표시한다. |

첫 구현 Change는 1–2의 세로 연결을 대표 fixture 하나에서 입증한 뒤 실패 fixture로 넓힌다. 3은 기존 경계의 검증과 안내로 시작하며 recovery 권한을 추가하는 변경은 요구하지 않는다. 4는 별도 승인 후 진행한다. Record 직렬화의 exact fields, 저장·읽기 상한과 replay 지원 version의 선택은 구현 Change에서 크기와 호환성 근거로 확정한다. Reader를 도입한 뒤 writer를 활성화하면 기존 기록을 계속 읽을 수 있다. Writer를 되돌려도 이미 저장한 기록은 회수할 수 있게 유지한다.

### Core And Observation Failure Checks

| Injected Failure | Required Result |
| --- | --- |
| 필수 attempt·clock·tool·응답 저장 또는 terminal manifest 쓰기 실패 | `completed`가 게시되지 않는다. 저장 실패와 앞서 생성된 근거를 회수할 수 있고 추가 모델 호출이 없다. |
| 초기 remote Prompt 조회 실패 | `error / prompt_unavailable`을 반환하며 모델과 local fallback 호출은 각각 0건이다. |
| SDK ID 부재, link 쓰기 실패, 진단 쓰기 실패, SDK 제출 또는 export 실패 | 성공 fixture에서 각 실패를 독립적으로 주입한다. 실패 없는 실행과 같은 `completed` core 상태, 원문 및 필수 manifest 내용이 보존되고 모델 시도 수가 같다. 확인하지 못한 관측 링크·원격 수신은 성공으로 기록하지 않는다. |
| SDK 제출이나 flush가 반환됐으나 원격 수신 근거가 없음 | 제출·flush 상태만 확인된다. 원격 조회와 사람 평가는 각 근거를 얻기 전까지 미확인이다. |

정상 관측은 메모리 exporter에서 실제 generation과 tool의 parent·시각과 로컬 digest 연결을 대조한다. 실패 주입은 core 결과와 원격 관측을 각각 단언한다. [Independent External Evaluation IO](../../openspec/specs/reliability-agentic-review/spec.md#requirement-independent-external-evaluation-io)
