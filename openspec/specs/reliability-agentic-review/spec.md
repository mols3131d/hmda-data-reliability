# reliability-agentic-review Specification

## Purpose

`null_spike`의 불변 사건 snapshot과 결정론적 사실을 유지하면서 제한된 read-only 도구 조사·한국어 보고·caller가 별도로 승인받은 복구 요청의 위임 조합을 제공한다. Native Prompt·모델·도구·원문·실패를 같은 invocation 근거로 연결하고 API와 합성 Dataset 실험이 공통 실행을 사용한다. `completed`는 구조와 로컬 저장의 완료이지 사실성·검토 가치·승인이나 mutation 권한이 아니다. 과거 실행의 identity·파일·Git 기록은 보존한다.

## Requirements

### Requirement: Structured null-spike review input

`AgenticReviewInput`은 `null_spike` Incident·RemediationDraft·하나 이상의 Evidence·caller가 제공한 non-empty `project_revision`의 깊은 복사본을 호출 단위로 보존해야 한다(SHALL). 입력은 prompt 이름·버전·실행 권한을 선택할 수 없다(MUST NOT). Incident와 draft의 type·ID·asset·partition이 같고 양쪽의 참조 집합은 중복 없는 Evidence ID 집합과 일치해야 한다(SHALL). 모든 Evidence payload는 canonical JSON으로 표현할 수 있어야 한다(SHALL).

#### Scenario: Valid evidence-bound input

- **WHEN** identity·complete Evidence set·unique canonical target·project revision이 유효할 때
- **THEN** 시스템은 불변 snapshot으로 bounded investigation을 실행할 수 있어야 한다(SHALL).
- **AND** caller가 원본의 중첩 list나 mapping을 수정해도 실행 snapshot은 바뀌어서는 안 된다(MUST NOT).

#### Scenario: Mismatched input is rejected before invocation

- **WHEN** incident/draft identity 또는 Evidence reference set이 다를 때
- **THEN** 입력 생성에서 거부하고 provider·tool·recovery를 호출해서는 안 된다(MUST NOT).
- **AND** Dataset task는 이 거부를 `input_rejected`로 보고해야 한다(SHALL).

#### Scenario: Referenced contextual evidence retains its own identity

- **WHEN** 다른 asset 또는 partition의 명시적 contextual Evidence가 함께 제공될 때
- **THEN** canonical target은 incident에 일치하고 contextual Evidence는 자체 identity를 유지해야 한다(SHALL).

#### Scenario: Noncanonical evidence payload is rejected

- **WHEN** canonical profile 또는 contextual Evidence의 payload를 canonical JSON으로 표현할 수 없을 때
- **THEN** 모델·도구 호출 전에 입력을 거부해야 한다(SHALL).

#### Scenario: Canonical evidence determines the target and facts

- **WHEN** target column과 canonical 수치를 결정할 때
- **THEN** 사건과 같은 asset·partition의 유일한 `rule=null_spike` profile Evidence에서 non-empty column과 유한한 baseline/current null rate·delta·threshold를 유도해야 한다(SHALL).

#### Scenario: Invalid canonical target evidence

- **WHEN** canonical target이 없거나 둘 이상이거나 column·required numeric fact가 없거나 비유한 값일 때
- **THEN** 모델·도구 호출 전에 입력을 거부해야 한다(SHALL).

#### Scenario: Unsupported incident type

- **WHEN** `null_spike` 이외의 incident type이 제공될 때
- **THEN** provider·approval·recovery 없이 입력을 거부해야 한다(SHALL).

### Requirement: Canonical provider input projection

시스템은 초기 provider 입력과 invocation provenance에 같은 bounded canonical projection을 사용해야 한다(SHALL). Incident의 ID·type·asset·partition·status·severity, 선택한 Evidence의 제한된 summary·허용 facts·provenance, draft의 identity·근거 참조·영향 asset·권고·검증·승인 필요 여부, 결정론적 facts·bounded context만 전달해야 한다(SHALL). Credential·DB connection·원시 row·범용 파일 경로·비허용 payload는 자동 포함할 수 없다(MUST NOT). Prompt 언어와 native lifecycle은 [Prompt 명세](../review-ai-prompt-engineering/spec.md)를 따라야 한다(SHALL).

#### Scenario: Canonical projection is deterministic and bounded

- **WHEN** 같은 snapshot을 반복 render할 때
- **THEN** 같은 canonical JSON bytes와 digest를 만들고 allowlist 밖 필드를 전달해서는 안 된다(MUST NOT).

#### Scenario: Prompt-injection text remains data

- **WHEN** 사례 자료 또는 도구 결과에 명령문이 있을 때
- **THEN** 자료로만 serialize하고 system 지시·tool argument schema·권한으로 승격해서는 안 된다(MUST NOT).

#### Scenario: Investigation data stays separate from instructions and historical facts

- **WHEN** Evidence·draft·이전 모델 답변 또는 도구 결과로 메시지를 구성할 때
- **THEN** 자료가 system 지시·도구 허용 범위·권한을 바꿔서는 안 된다(MUST NOT).
- **AND** 도구가 추가한 관측을 원입력의 과거 사실과 구별해야 한다(SHALL).

#### Scenario: Oversized prompt is rejected before provider invocation

- **WHEN** 초기 또는 누적 메시지가 configured `max_prompt_bytes`를 넘을 때
- **THEN** 해당 provider 호출을 시작하지 않고 `error / prompt_too_large`와 이미 보존한 기록을 반환해야 한다(SHALL).

### Requirement: Bounded review context

시스템은 유효한 input에서 incident 판단에 관련된 Evidence를 stable priority와 identity로 선택·투영하는 immutable `BoundedReviewContext`를 제공해야 한다(SHALL). Canonical target을 포함해 identity·source·asset·partition·observation time·bounded facts·provenance를 보존하고 raw log·전체 row·database 또는 allowlist 밖 payload를 포함해서는 안 된다(MUST NOT). 제공되지 않은 source는 `missing_evidence`, 확정되지 않은 원인·맥락은 `unconfirmed_context`로 구분해야 한다(SHALL).

#### Scenario: Context selects bounded evidence and preserves provenance

- **WHEN** canonical Evidence와 관련 metadata·lineage·validation Evidence가 제공될 때
- **THEN** limit 안에서 canonical target을 포함한 stable selection과 각 Evidence의 provenance를 보존해야 한다(SHALL).

#### Scenario: Missing and unconfirmed context remain distinct

- **WHEN** 일부 source가 없고 원인도 확정되지 않았을 때
- **THEN** source 누락과 미확정 내용을 서로 다른 gap으로 기록해야 한다(SHALL).

#### Scenario: Context projection is bounded and replayable

- **WHEN** 같은 input으로 context를 반복 생성할 때
- **THEN** 같은 projection·digest를 만들고 크기와 Evidence 수 한도를 지켜야 한다(SHALL).

#### Scenario: Oversized context is rejected before invocation

- **WHEN** context가 설정 한도를 넘을 때
- **THEN** remote prompt·provider·tool 호출 전에 `error / context_too_large`와 로컬 실패 manifest를 반환하고 성공 보고를 합성해서는 안 된다(MUST NOT).

#### Scenario: Prompt-visible evidence references match the bounded allowlist

- **WHEN** bounded context에서 canonical input을 만들 때
- **THEN** draft의 인용 가능한 Evidence reference는 선택된 context Evidence ID로 제한해야 한다(SHALL).

### Requirement: Current review surface

공개 API는 `hmda_reliability.reliability_ai`의 `investigate_incident`와 `execute_delegated_task`, 합성 CLI는 `python -m hmda_reliability.reliability_ai.evaluation.experiment`여야 한다(SHALL). API와 CLI는 같은 bounded investigation·native prompt 경로와 기존 `AgenticReviewInput` 계약을 사용해야 한다(SHALL). `review_ai` package·고정 3단계 실행·옛 설정 alias·로컬 prompt fallback을 제공하거나 과거 파일·Inbox·Git 실행의 identity나 bytes를 삭제·재작성해서는 안 된다(MUST NOT). Langfuse SDK는 고정 기본 의존성이며 import만으로 원격 연결·모델 호출을 시작해서는 안 된다(MUST NOT).

#### Scenario: Current API has one execution contract

- **WHEN** 공개 조사 API 또는 실험 CLI를 호출할 때
- **THEN** 같은 native prompt·도구·예산 계약을 사용하고 과거 실행 모드를 선택할 수 없어야 한다(SHALL).

#### Scenario: Imports stay offline

- **WHEN** package를 import하거나 기본 offline suite를 실행할 때
- **THEN** 원격 Prompt·Dataset 또는 실제 모델을 요구해서는 안 된다(MUST NOT).

### Requirement: Typed review result boundary

조사는 `InvestigationResult`에 `completed`, `budget_exhausted`, `tool_cycle_detected`, `error`와 원인별 failure code를 반환해야 한다(SHALL). 입력의 사건 identity·결정론적 facts, 모델의 findings·hypotheses·uncertainties, 실제 도구 기록·turn·원문 경로·manifest를 구분해야 한다(SHALL). 모델 수치로 canonical facts를 대체해서는 안 된다(MUST NOT). `completed`는 구조 검증과 필수 로컬 근거 저장 완료를 뜻하며 사실성·검토 가치·사람 승인·실행 허가를 보장해서는 안 된다(MUST NOT). JSON·구조·provider·시간·저장 실패 시 이전 부분 기록을 유지하며 성공 요약이나 완성 보고를 합성해서는 안 된다(MUST NOT).

#### Scenario: Completed result requires retained provenance

- **WHEN** 유효한 최종 결과와 필수 원문·manifest가 저장될 때
- **THEN** `completed`와 회수 가능한 경로를 반환해야 한다(SHALL).

#### Scenario: Failure never exposes a complete output

- **WHEN** 파싱·구조·provider·예산·저장이 실패할 때
- **THEN** 실패 상태·code와 보존한 partial 근거를 반환하고 성공을 합성해서는 안 된다(MUST NOT).

### Requirement: Provider-compatible bounded invocation

호출은 `runtime_ai` 공통 OpenAI-compatible adapter로 Ollama와 OpenAI를 지원해야 한다(SHALL). 차이는 credentials-free URL·SecretStr credential·model·bounded 설정으로 표현하고 URL userinfo·query·fragment와 도메인별 provider business rule은 금지한다(MUST NOT). Non-streaming·temperature 0·bounded output tokens와 허용된 도구 정의를 사용하고, tool call과 결과의 ID·순서·원문을 유지해야 한다(SHALL). 도구와 충돌하는 JSON forcing, SDK 자체 재시도와 invalid output 생성 재시도는 금지하며, 설정된 transport retry만 허용한다(MUST).

#### Scenario: Local and cloud-compatible configuration

- **WHEN** 같은 사례에 다른 OpenAI-compatible endpoint를 설정할 때
- **THEN** 같은 domain 실행·Runtime adapter를 사용해야 한다(SHALL).

#### Scenario: Provider timeout or unavailability

- **WHEN** timeout·connection failure·bounded retry 소진이 발생할 때
- **THEN** 구분 가능한 failure code와 실제 attempt·latency를 보존해야 한다(SHALL).

#### Scenario: Text invocation keeps history without JSON forcing

- **WHEN** 모델 호출과 도구 결과가 누적될 때
- **THEN** matching history를 보존하고 `response_format`을 강제해서는 안 된다(MUST NOT).

### Requirement: Local provider response retention

각 bounded provider 응답은 파싱·완료·예산 판정 전에 caller의 artifact root 아래 create-only private atomic 파일로 저장해야 한다(SHALL). 공백·개행·빈 본문을 포함한 UTF-8 bytes를 변경해서는 안 된다(MUST NOT). Tool-call-only 응답도 raw content와 구조화된 call 자료를 함께 추적해야 한다(SHALL). Invocation identity는 반복 실행 간 충돌하지 않아야 한다(SHALL).

원문 저장 실패는 명시적인 오류로 종료하고 이후 저장 실패에도 이미 회수 가능한 경로를 유지해야 한다(SHALL). 원문을 자동 콘솔 로그·metadata에 복제해서는 안 된다(MUST NOT). 허가된 합성 실험의 명시적 input/output 외에 credential·provider 예외·개인 절대 경로·전체 설정을 원격 전송해서는 안 된다(MUST NOT).

#### Scenario: Invalid stage text remains inspectable

- **WHEN** 빈 본문·invalid JSON·알려진 미완료 응답이 반환될 때
- **THEN** 거부 전에 raw bytes를 보존하고 해당 turn의 경로에서 읽을 수 있어야 한다(SHALL).

#### Scenario: Retained raw precedes remote output

- **WHEN** Runtime이 bounded 응답을 반환할 때
- **THEN** 원격 output 갱신 전에 로컬 원문을 저장하고 관측 장애가 이를 삭제하거나 재호출을 유발해서는 안 된다(MUST NOT).

#### Scenario: Unavailable calls have no response file

- **WHEN** preflight 거부 또는 본문 없는 전송 실패가 발생할 때
- **THEN** 존재하지 않는 원문 경로를 성공 근거로 반환해서는 안 된다(MUST NOT).

### Requirement: Versioned human utility evaluation

사람의 `added_value`, `actionability`, `evidence_awareness`, `uncertainty_handling`, `prioritization` 평가와 명시적 채택 의견은 Langfuse native Score Config·annotation·Annotation Queue·비교 UI에서 관리해야 한다(SHALL). 로컬 ReviewValue 평가·합계·비교 저장 모델·Markdown 평가 renderer·점수 조회와 별도 완비 판정기를 제공해서는 안 된다(MUST NOT).

사람이 다섯 기준의 0·1·2 의미와 실제 출력에 근거해 판단하도록 안내해야 한다(SHALL). SDK/API·자동 evaluator 점수·Queue 완료를 사람의 독립 평가나 채택 의견으로 취급해서는 안 된다(MUST NOT). 서버에서 확인하지 않은 사람·평가·원격 상태를 합성해 완료로 기록해서는 안 된다(MUST NOT).

#### Scenario: Human evaluation uses the native UI

- **WHEN** 사람이 실제 experiment output을 평가할 때
- **THEN** UI의 Config·annotation·Queue를 사용하고 프로젝트 CLI가 점수·작성자·comment를 다시 읽어 별도 완료 판정을 만들지 않아야 한다(SHALL).

### Requirement: Baseline and candidate utility comparison evidence

Baseline/candidate는 Langfuse native experiment 비교 화면에서 동일 Dataset version·사례·평가 기준과 의도한 변경 변수를 확인해 대조해야 한다(SHALL). 실제 prompt name/version·model·project revision·workflow·실제 메시지와 output digest를 보존해야 한다(SHALL). 코드 변경이 비교 변수이면 서로 다른 실제 revision을 허용하고 같은 값으로 보이도록 출처를 재작성해서는 안 된다(MUST NOT).

별도 비교 저장 모델·점수 delta·합계·호환 loader·자동 채택 판정기를 제공해서는 안 된다(MUST NOT). 실패·누락·미평가 사례를 숨기거나 점수·Queue 완료로 GitHub 승인·병합·recovery 권한을 생성해서는 안 된다(MUST NOT).

#### Scenario: Native comparison retains real execution conditions

- **WHEN** 사람이 같은 Dataset의 두 experiment run을 비교할 때
- **THEN** 양쪽 실제 revision·prompt version·model과 실패 사례를 확인할 수 있어야 하고 도구가 채택 판단을 대신 생성해서는 안 된다(MUST NOT).

### Requirement: Advisory and read-only boundary

Investigation은 입력 truth·Evidence·draft·Approval·RecoveryProposal·대상 data/database를 변경할 수 없다(MUST NOT). 파일 쓰기는 private create-only 근거와 기존 artifact reader lock으로 제한한다(SHALL). 모델 답변·ActionProposal·Task approval flag·상위 모델 위임은 권한을 부여할 수 없다(MUST NOT). 위임 실행의 복구는 caller의 별도 authoritative approved request를 기존 deterministic executor에 전달할 때만 허용한다(SHALL). Task allowlist·동일 사건 binding·exact proposal Approval·stale 검사·재검증·멱등성·실패 reconciliation을 지켜야 한다(SHALL).

#### Scenario: Completed review does not mutate reliability state

- **WHEN** investigation이 completed될 때
- **THEN** 사건 truth·draft·대상 data와 recovery/approval 상태가 바뀌지 않아야 한다(SHALL).

#### Scenario: Action-like advisory remains non-executable

- **WHEN** 모델 답변 또는 ActionProposal이 실행을 권고할 때
- **THEN** 승인·RecoveryProposal·mutation request를 생성하거나 executor를 자동 호출해서는 안 된다(MUST NOT).
- **AND** AI 제안을 authoritative request로 자동 변환해서는 안 된다(MUST NOT).

#### Scenario: Rejected or unavailable review remains contained

- **WHEN** 입력·provider·파싱·예산·저장이 실패할 때
- **THEN** 결정론적 결과와 target data를 보존하고 위임된 mutation을 시작해서는 안 된다(MUST NOT).

### Requirement: Native synthetic dataset experiments

최초 Prompt·합성 Dataset 등록은 명시적 setup에서만 수행하고 반복 실험은 기존 Dataset을 조회해야 한다(SHALL). 실험은 Dataset item·Prompt version·Score Config·Annotation Queue를 만들거나 수정해서는 안 된다(MUST NOT). Native SDK Dataset task의 직렬 실행·결과 표시를 사용하고 각 결과의 전체 `InvestigationResult`와 실행 조건을 보존해야 한다(SHALL). Dataset item ID multiset 불일치나 실패 항목이 있으면 CLI는 실패해야 한다(SHALL). Oracle·controls·expected output·검토자 질문은 모델 입력에 포함할 수 없으며 관측 실패로 모델을 재실행해서는 안 된다(MUST NOT).

#### Scenario: Setup is separate from repeated experiments

- **WHEN** 등록된 Dataset으로 반복 실험할 때
- **THEN** native task만 실행하고 원격 bootstrap·점수 조회를 수행해서는 안 된다(MUST NOT).
- **AND** Dataset 이름·run 이름·timezone-aware version·model·prompt label·실제 revision·적용 예산을 식별할 수 있어야 한다(SHALL).

#### Scenario: Setup and experiments use the current entrypoints

- **WHEN** CLI로 합성 평가를 준비하거나 실행할 때
- **THEN** 최초 등록은 `python -m hmda_reliability.reliability_ai.evaluation.setup`, 반복 실행은 `python -m hmda_reliability.reliability_ai.evaluation.experiment`로 분리해야 한다(SHALL).
- **AND** 표준 `LANGFUSE_*`, `OPENAI_BASE_URL`, `OPENAI_API_KEY`와 기존 artifact root를 사용하고 옛 전용 환경 설정을 재해석해서는 안 된다(MUST NOT).

#### Scenario: Dataset expectations remain reviewer data

- **WHEN** 합성 item을 조사할 때
- **THEN** item의 허용 input만 모델 자료로 사용해야 한다(SHALL).

#### Scenario: Omitted task exceptions cannot produce success

- **WHEN** SDK가 task exception 항목을 결과에서 제외하거나 항목을 중복 반환할 때
- **THEN** CLI는 불완전성을 보고하고 nonzero로 끝나야 한다(SHALL).

### Requirement: Verified model IO observation linkage

Native generation은 실제 모델 호출 구간마다 적용 prompt 객체·실제 version·model·메시지·반환 usage와 로컬 보존 이후의 output을 연결해야 한다(SHALL). Tool observation은 같은 조사 아래 generation과 sibling으로 실제 실행 입력·결과·상태를 보존해야 한다(SHALL). 전체 loop를 하나의 generation으로 감추거나 실행 뒤 빈 observation을 재생성해서는 안 된다(MUST NOT).

허가된 합성 실행만 실제 compiled system·history·tool IO를 명시적 원격 input/output에 보낼 수 있어야 한다(SHALL). Credential·개인 경로·provider 예외를 자동 캡처하거나 본문을 metadata에 복제해서는 안 된다(MUST NOT).

#### Scenario: Generations observe real call duration and prompt

- **WHEN** provider 또는 도구를 실제 호출할 때
- **THEN** 각 실행 구간과 prompt·model·usage·matching tool result를 trace에서 구별할 수 있어야 한다(SHALL).

#### Scenario: Missing responses stay failures

- **WHEN** 응답 본문 없이 호출이 실패할 때
- **THEN** 성공 output을 합성하지 않고 실제 failure와 보존한 경로만 남겨야 한다(SHALL).

### Requirement: Independent external evaluation IO

시작에 필요한 remote prompt 조회 실패는 모델 호출 전 `error / prompt_unavailable`로 끝내고 local seed로 fallback해서는 안 된다(MUST NOT). 모델 실행 이후의 관측 전송 실패는 core status·원문·manifest와 분리하고 재호출·결과 변경을 유발해서는 안 된다(MUST NOT).

SDK native timeout·retry·cache·flush lifecycle을 사용하고 별도 subprocess watchdog 또는 외부 I/O 강제 deadline을 제공해서는 안 된다(MUST NOT). Core 예산이 SDK flush나 process 종료의 wall-clock 상한을 보장한다고 표현해서는 안 된다(MUST NOT). SDK 제출·flush 반환·실제 원격 조회·사람 평가는 구분해야 한다(SHALL).

#### Scenario: Prompt startup failure prevents model execution

- **WHEN** remote prompt를 읽지 못할 때
- **THEN** 모델·local fallback 없이 정제된 prompt failure로 종료해야 한다(SHALL).

#### Scenario: Observation failure preserves local results

- **WHEN** 모델 실행 후 관측 전송이 실패할 때
- **THEN** 로컬 결과를 보존하고 모델을 재호출해서는 안 된다(MUST NOT).

### Requirement: Bounded incident tools

시스템은 typed schema·추가 인자 금지·capability allowlist로 제한한 읽기 전용 도구만 노출해야 한다(SHALL). 기본 registry는 사건 Evidence 조회와 canonical target profile 비교를 제공하고 dbt 영향 도구는 trusted caller가 artifact pair를 지정했을 때만 제공해야 한다(SHALL). 미연결 도구 광고, 빈 성공 관측, 입증되지 않은 no-impact, SQL·파일 경로·다른 column이나 incident asset으로의 범위 확장을 허용해서는 안 된다(MUST NOT). Profile 비교는 사건 snapshot의 근거를 보존하고, dbt 결과는 동일 읽기 경계에서 식별한 current artifact 관측으로 기록해야 한다(SHALL).

#### Scenario: Bound profile comparison returns observed facts

- **WHEN** 사건의 target column에 대한 프로파일 비교가 성공할 때
- **THEN** 사건 snapshot의 baseline·current·delta와 Evidence ID·source·관측 시각·가용 snapshot reference를 반환해야 한다(SHALL).

#### Scenario: Profile comparison stays within the incident column

- **GIVEN** 사건의 target column에서 baseline이 0.01, current가 0.21일 때
- **WHEN** 프로파일 비교를 요청할 때
- **THEN** target column 요청은 0.01·0.21·delta 0.20을 반환하고 다른 column 요청은 거부해야 한다(SHALL).

#### Scenario: Configured dbt projection is distinct from incident evidence

- **WHEN** trusted artifact pair로 사건 asset의 영향을 조회할 때
- **THEN** 실제 downstream 결과와 동일 읽기 경계에서 확인한 artifact pair projection ID·관측 시각을 반환하고 모델이 path 또는 asset 범위를 바꾸지 못해야 한다(SHALL).
- **AND** current artifact 관측으로 표시하고 과거 사건 Evidence를 소급 대체해서는 안 된다(MUST NOT).

#### Scenario: Unavailable or invalid capabilities remain failures

- **WHEN** handler가 없거나 인자가 invalid하거나 artifact를 읽을 수 없을 때
- **THEN** 미연결 capability는 노출하지 않고 잘못된 호출은 오류로 기록해야 한다(SHALL).

### Requirement: Bounded investigation budgets

시스템은 각 provider·tool 호출 직전에 monotonic 잔여 시간과 누적 prompt bytes·tool call 상한을 확인해야 한다(SHALL). 한 응답에 여러 tool call이 있어도 개별 dispatch마다 한도를 지켜야 한다(SHALL). 같은 요청의 반복 순환은 기록하고 중단해야 한다(SHALL). 정상 종료를 위해 불필요한 도구 호출 횟수를 강제해서는 안 된다(MUST NOT).

유한한 양수의 connect/read timeout과 전체 실행 예산을 설정하고 생략한 세부 timeout만 공통 기본값을 사용해야 한다(SHALL). Retry·backoff·후속 호출은 잔여 예산 안에서만 시작하고 전송 대기를 잔여 시간 이하로 줄여야 한다(SHALL). 늦은 bounded 응답은 보존하되 완료로 채택해서는 안 된다(MUST NOT). 진행 중인 동기 provider·handler의 강제 취소나 원격 추론 중단을 보장해서는 안 된다(MUST NOT).

#### Scenario: Batched calls cannot exceed the budget

- **WHEN** 모델이 잔여 한도보다 많은 도구를 한 번에 요청할 때
- **THEN** 허용 수를 넘는 handler는 실행하지 않고 예산 소진을 반환해야 한다(SHALL).

#### Scenario: Late responses and expired workflows stop follow-up

- **WHEN** 응답 반환 또는 저장 사이에 전체 시간이 소진될 때
- **THEN** 회수한 원문은 유지하되 추가 provider·tool 호출과 completed 채택을 중단해야 한다(SHALL).

#### Scenario: Explicit phase settings and retries remain bounded

- **WHEN** 세부 timeout과 retry를 설정할 때
- **THEN** 세부 설정이 우선하며 잔여 예산 밖 시도·backoff 없이 timeout과 connection failure를 구분해야 한다(SHALL).

#### Scenario: Repeated exploration terminates

- **WHEN** 동일한 도구와 인자를 반복 요청할 때
- **THEN** 무한 탐색 없이 `tool_cycle_detected`와 이전 기록을 반환해야 한다(SHALL).

### Requirement: Investigation provenance and failure retention

각 invocation은 충돌하지 않는 identity, 실제 revision·input snapshot·설정·prompt name/version·메시지 digest, turn별 응답·usage·attempt·latency·도구 기록과 최종 상태를 연결해야 한다(SHALL). Record·manifest는 bounded private create-only atomic 파일로 보존하고 실패 시 기존 파일을 덮어쓰거나 삭제해서는 안 된다(MUST NOT). 깊은 JSON 또는 결과 직렬화 실패도 원문을 잃거나 성공으로 바뀌어서는 안 된다(MUST NOT).

#### Scenario: A later failure preserves earlier evidence

- **WHEN** 앞선 turn 저장 후 다음 호출·파싱·직렬화가 실패할 때
- **THEN** 회수 가능한 원문·도구 결과·digest·partial 경로와 명시적 실패를 유지해야 한다(SHALL).

#### Scenario: Persistence failure cannot become success

- **WHEN** 원문·결과·manifest 쓰기가 실패하거나 경로가 충돌할 때
- **THEN** 오류와 이미 생성한 경로를 반환하고 completed를 반환해서는 안 된다(MUST NOT).

### Requirement: Delegated task limits and recovery reporting

위임 실행은 Task·caller 허용 도구의 교집합과 더 작은 tool/time 예산을 적용해야 한다(SHALL). Goal·task ID·requester/recipient·명시된 snapshot references를 사건 입력과 추적하며, 충돌은 실행 전에 거부해야 한다(SHALL). 허용 action·approval flag는 복구 권한을 만들 수 없다(MUST NOT). `ReportEnvelope`은 인간 또는 supervisor 수신자, facts·hypotheses·제안·영수증·근거·차단/미확정·다음 요청을 구별하고 실제 조사·승인·mutation·재검증에 따른 결과 상태를 반환해야 한다(SHALL). 영수증에 authoritative domain result·proposal/approval ID·mutation/reconciliation을 보존해야 한다(SHALL).

#### Scenario: Task limits cannot be widened by the model

- **WHEN** Task가 일부 도구만 허용하고 더 작은 예산을 줄 때
- **THEN** 실제 호출은 그 제한을 넘지 않고 모델·상위 위임이 이를 확대하지 못해야 한다(SHALL).

#### Scenario: Failed investigation prevents recovery

- **WHEN** 조사가 completed가 아닐 때
- **THEN** 보고는 실패 원인을 보존하고 approved request가 있어도 mutation을 시작해서는 안 된다(MUST NOT).

#### Scenario: Recovery request belongs to the investigated incident

- **WHEN** approved request의 incident·target·partition이 조사 입력과 다르거나 복구 요청 둘이 동시에 제공될 때
- **THEN** mutation 전에 거부하고 임의로 한 요청을 선택해서는 안 된다(MUST NOT).

#### Scenario: Report status reflects the actual outcome

- **WHEN** 위임 실행 결과를 보고할 때
- **THEN** 실제 조사·승인·mutation·재검증 결과에 맞춰 `completed`, `awaiting_approval`, `blocked`, `failed`, `partial` 중 상태를 반환해야 한다(SHALL).

#### Scenario: Partial and unknown execution states remain visible

- **WHEN** mutation 후 검증·freshness·reconciliation이 실패하거나 상태 불명 오류가 발생할 때
- **THEN** domain result와 실제 또는 미보고 상태를 보존하고 성공으로 축약해서는 안 된다(MUST NOT).
- **AND** 도메인이 mutation 상태를 보고하지 않은 오류는 `not_reported`로 보존하고 실행 전 상태였다고 추정해서는 안 된다(MUST NOT).

### Requirement: Deterministic investigation evaluation

Offline suite는 network 없이 입력·canonical facts·context·실제 도구 gateway·history·예산·파싱·직렬화·저장 실패·위임·승인 분리를 독립 oracle로 검증해야 한다(SHALL). 정상·거부·빈 응답·invalid/깊은 JSON·미완료·cycle·batch 초과·provider·부분 mutation·관측 실패를 포함하고 assertion을 약화해 실패를 숨겨서는 안 된다(MUST NOT).

실제 모델 품질은 명시적 native 합성 실험과 사람 rubric으로만 평가해야 한다(SHALL). Offline 통과·completed·SDK 반환을 한국어 준수·정확성·검토 가치·원격 적재·사람 승인으로 해석해서는 안 된다(MUST NOT). 비교는 실제 실행한 후보만 같은 Dataset version·사례·기준으로 수행하고 실패·미평가 항목을 보존해야 한다(SHALL).

#### Scenario: Offline tests preserve truth and authority

- **WHEN** fake provider와 실제 로컬 artifact로 정상·실패 경로를 반복 검증할 때
- **THEN** canonical facts·상태·근거를 확인하고 무승인 target mutation이 없어야 한다(SHALL).

#### Scenario: Live results retain actual execution conditions

- **WHEN** Ollama native experiment를 명시적으로 실행할 때
- **THEN** 실제 revision·Dataset version·prompt·model/context 설정·원문·도구·usage·지연·실패와 별도의 사람 평가 상태를 기록해야 한다(SHALL).

### Requirement: Bounded synthetic investigation records

시스템은 명시적으로 선택한 `null-spike-zero-baseline@v1` 합성 조사만 `null-spike/v1` 형식으로 기록해야 한다(SHALL). 새 기록은 비공개 생성 전용이며 읽기와 쓰기 모두 UTF-8 파일당 256 KiB, 조사당 2 MiB, 64개 파일, 시각 표본 256개 이내여야 한다(SHALL). 호출 소속, 길이, 무결성, 순서와 호환성을 검증해야 한다(SHALL).

#### Scenario: Historical results survive disabled recording

- **WHEN** 새 기록을 끄고 기존 조사를 읽을 때
- **THEN** 기존 무버전 manifest는 현행 최대치 115 MiB + 64 KiB 이내에서 결과를 복원하고 재생은 `legacy`로 거절한다. 완전한 v1 기록은 계속 재생한다.
- **AND** 누락, 손상, 크기 초과, 구버전, 미지원 버전과 순서 오류를 서로 구분하며 과거 경로를 따라가지 않는다.

#### Scenario: Synthetic data stays local

- **WHEN** 합성 조사를 기록할 때
- **THEN** 고정 프로필·근거 참조, 코드 리비전, 합성 Prompt·메시지, 도구 정의와 호출·응답, 합성 모델 응답 원문과 정제된 실패, 예산·시도·시각·판정·결과 및 무결성 정보만 허용한다.
- **AND** 자격 증명, 주소, 로컬 경로, 예외 원문, 원천 행, 평가 정답과 외부 관측 본문을 포함하지 않는다. 허용 범위 밖 입력은 저장 전에 거절한다.

### Requirement: Ordered attempt and decision evidence

시스템은 조사 시작을 0초로 하여 유한하고 감소하지 않는 상대 시각을 판정 지점 순서대로 보존하고, 각 턴의 전송 시도와 도구 호출을 식별해야 한다(SHALL). 필수 근거 저장 실패를 완료로 처리하거나 선택적 관측 실패로 조사를 재호출해서는 안 된다(MUST NOT).

#### Scenario: Retry and interruption

- **WHEN** 전송 대역을 호출하고 실패 후 재시도를 판단할 때
- **THEN** 시도 직전에 시작을 확정하고 요청 digest, timeout, 시작·종료 시각, 응답 또는 오류 코드와 재시도 가능성, 실제 대기와 재시도 결정을 다음 시도 전에 보존한다.
- **AND** 시작만 있으면 전송 여부 미확정으로 재생을 거부하며 성공이나 자동 재호출의 근거로 사용하지 않는다.

#### Scenario: Evidence and diagnostics fail independently

- **WHEN** 필수 기록 또는 최종 게시가 실패할 때
- **THEN** 후속 호출을 막고 저장 실패와 회수 가능한 원문을 남긴다. 선택적 관측 기록만 실패하면 필수 결과와 재생 가능성을 유지한다.

### Requirement: Deterministic offline investigation replay

재생은 같은 조사·재시도 로직으로 기록한 입력과 시각을 한 번씩 순서대로 소비하고, 재계산한 요청·대기·기한·도구·결과·근거 참조·중단 사유를 대조해야 한다(SHALL). 실제 전송, 원격 관측, 현재 도구와 dbt 조회, 위임·복구 호출, 원본·대상 데이터·승인 상태 변경은 금지한다(MUST NOT).

#### Scenario: Deadline after response storage

- **WHEN** 예산 10초에서 8초에 같은 도구 요청을 받고 필수 저장 직후 각각 9초와 11초를 읽을 때
- **THEN** 전자는 도구 실행 후 완료하고 후자는 원문을 유지한 채 도구 진입 전 `workflow_budget_exhausted`로 중단한다. 두 기록 모두 원래 결과와 일치하면 `replayed`다.
- **AND** 11초 기록을 9초의 기대 판정과 비교하면 저장 직후 기한 판정을 최초 차이로 `diverged`를 반환한다. 불완전하거나 호환되지 않는 근거는 이유와 함께 `unreplayable`로 구분한다.

#### Scenario: Historical inputs and failures

- **WHEN** 조사 이후 합성 dbt 산출물을 교체하고 재생할 때
- **THEN** 사건 시점 프로필과 당시 도구가 반환한 별도 projection 식별자·관측 시각·결과를 유지한다.
- **AND** 0바이트 응답, 동일 도구 반복, 전송 실패 뒤 재시도 성공을 각각 원래의 실패 또는 성공으로 재현한다.

#### Scenario: Deadline at final publication

- **WHEN** 완료 결과의 원자적 게시 직전까지 기한 안이고 연결 직후 처음 만료될 때
- **THEN** 완료 파일을 회수하고 기한 만료를 게시한 원래 판정을 재현한다. 선택적 진단과 재생 근거 보관은 이 완료 기한을 연장하지 않는다.
