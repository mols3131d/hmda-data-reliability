# reliability-incident-detection Specification

## Purpose

baseline과 current profile의 차이를 rule 기반 Data Reliability Incident와 연결 evidence로 변환하는 detection 계약을 정의한다.

## Requirements

### Requirement: Rule-based profile comparison

시스템은 비교 가능한 baseline `ProfileSnapshot`과 current `ProfileSnapshot`을 비교해 row count drop, null spike, schema drift와 freshness delay를 각 규칙의 탐지 조건에 따라 독립적으로 평가해야 한다(SHALL). Volume/null의 변화가 없다는 이유로 schema나 freshness 탐지를 생략해서는 안 된다(MUST NOT).

#### Scenario: Normal comparison

- **GIVEN** 행 수와 null rate 및 schema가 같고 current freshness age가 설정한 최대 나이 미만일 때
- **WHEN** volume/null threshold를 각각 0으로 설정해 탐지할 때
- **THEN** incident를 생성하지 않아야 한다.

#### Scenario: Incompatible profile pair

- **WHEN** baseline과 current profile의 asset identity 또는 partition identity가 다를 때
- **THEN** 시스템은 두 profile을 detection 대상으로 받아들이지 않아야 한다.

#### Scenario: Independent freshness and schema rules

- **GIVEN** 행 수와 null rate는 같고 volume/null threshold는 각각 0일 때
- **WHEN** schema hash가 바뀌거나 측정된 current freshness age가 최대 나이 이상일 때
- **THEN** 해당 schema/freshness incident를 생성하고 volume/null incident는 생성하지 않아야 한다.

### Requirement: Detection threshold validation

시스템은 `DetectionThresholds`의 모든 수치 입력(`volume_drop_ratio`, `null_spike_delta`, `freshness_max_age_minutes`)에 대해 유한한 값만 허용하고 `Infinity`, `-Infinity`, `NaN` 같은 비유한 입력을 입력 검증 단계에서 거부해야 한다(MUST). 유효한 `0` 및 양의 유한 임계값에 대해서는 기존 threshold-inclusive 탐지 의미론을 유지해야 하며(SHALL), 매우 큰 유한 `freshness_max_age_minutes`에서도 `OverflowError` 없이 freshness 탐지를 평가해야 한다(SHALL).

#### Scenario: Non-finite threshold input

- **WHEN** `volume_drop_ratio`, `null_spike_delta` 또는 `freshness_max_age_minutes`에 `inf`, `-inf`, `nan` 또는 이에 해당하는 비유한 입력이 제공될 때
- **THEN** `DetectionThresholds` 입력 검증이 오류로 거부하고 비유한 값으로 탐지를 실행하지 않아야 한다.

#### Scenario: Large finite freshness threshold

- **WHEN** `freshness_max_age_minutes`에 `timedelta` 표현 범위를 넘는 양의 유한한 수치가 제공되고 measured freshness로 탐지를 실행할 때
- **THEN** `OverflowError`로 중단되지 않고 `freshness_delay`를 생성하지 않아야 한다.

### Requirement: Volume drop detection

시스템은 baseline row count가 양수이고 current row count가 실제로 감소했으며 감소율이 configured ratio 이상일 때만 `volume_drop` incident를 생성해야 한다(SHALL). Ratio 0을 유효한 설정으로 허용하고 어떤 양의 감소도 탐지해야 한다(SHALL). Baseline row count가 0이면 분모가 없으므로 volume 비교를 제외하고 다른 규칙의 실행은 유지해야 한다(SHALL).

#### Scenario: Material volume drop

- **WHEN** baseline row count가 100, current row count가 40이고 threshold가 0.5일 때
- **THEN** `volume_drop` incident와 baseline/current row count 및 drop ratio evidence를 생성해야 한다.

#### Scenario: Zero threshold without decrease

- **WHEN** baseline row count가 100이고 current row count가 100 이상이며 threshold가 0일 때
- **THEN** `volume_drop` incident를 생성하지 않아야 한다.

#### Scenario: Zero threshold with positive decrease

- **WHEN** baseline row count가 100, current row count가 99이고 threshold가 0일 때
- **THEN** `volume_drop` incident와 drop ratio 0.01 evidence를 생성해야 한다.

#### Scenario: Positive ratio equality

- **WHEN** baseline row count가 100, current row count가 50이고 threshold가 0.5일 때
- **THEN** `volume_drop` incident를 생성해야 한다.

#### Scenario: Zero-row baseline

- **WHEN** baseline row count가 0일 때
- **THEN** `volume_drop` incident를 생성하지 않고 다른 규칙은 독립적으로 평가해야 한다.

### Requirement: Null spike detection

시스템은 baseline과 current 모두에 null rate가 관측된 column에 대해서만 `null_spike`를 평가해 비교 기준 대비 증가량이 configured delta 이상인 양의 증가일 때만 `null_spike`를 생성해야 한다(SHALL). Baseline에 없는 column은 `0.0`으로 간주해 `null_spike`를 생성해서는 안 되며(MUST NOT), baseline의 실제 `0.0`과 delta 0 설정은 유효하게 평가하고, column 집합이 달라도 다른 탐지 규칙은 유지해야 한다(SHALL).

#### Scenario: Material null spike

- **WHEN** 한 column의 null rate가 양의 threshold 이상 증가할 때
- **THEN** target column과 baseline/current null rate를 가진 evidence를 생성해야 한다.

#### Scenario: Zero threshold without increase

- **WHEN** 한 column의 null rate가 비교 기준과 같거나 낮고 threshold가 0일 때
- **THEN** 해당 column의 `null_spike` incident를 생성하지 않아야 한다.

#### Scenario: Zero threshold with positive increase

- **WHEN** 한 column의 null rate가 0.125에서 0.25로 증가하고 threshold가 0일 때
- **THEN** 해당 column의 `null_spike` incident와 delta 0.125 evidence를 생성해야 한다.

#### Scenario: Positive delta equality

- **WHEN** 한 column의 null rate가 0.125에서 0.25로 증가하고 threshold가 0.125일 때
- **THEN** 해당 column의 `null_spike` incident를 생성해야 한다.

#### Scenario: Column missing from baseline

- **WHEN** baseline `null_rates`에 없는 column이 current `null_rates`에 양의 null rate로 존재할 때
- **THEN** 임의의 `0.0`을 근거로 해당 column의 `null_spike` incident 또는 evidence를 생성하지 않아야 한다.

#### Scenario: Measured zero baseline null rate

- **WHEN** baseline `null_rates`에 `0.0`으로 측정된 column의 null rate가 current에서 threshold 이상 증가할 때
- **THEN** `baseline_null_rate=0.0`을 근거로 해당 column의 `null_spike` incident와 evidence를 생성해야 한다.

#### Scenario: Added or removed columns preserve schema drift and freshness

- **WHEN** current에 새 column이 추가되거나 baseline의 column이 current에서 제거되고 `schema_hash` 변경 및 `freshness_delay` 조건이 함께 존재할 때
- **THEN** 미관측 column의 `null_spike` 오탐 없이 `schema_drift`, `freshness_delay` 및 공통 관측 column의 `null_spike`를 생성해야 한다.

### Requirement: Schema drift detection

시스템은 baseline과 current schema hash가 다르면 `schema_drift` incident를 생성해야 한다(SHALL).

#### Scenario: Schema hash change

- **WHEN** baseline과 current의 schema hash가 다를 때
- **THEN** `schema_drift` incident와 두 schema hash를 추적할 수 있는 evidence를 생성해야 한다.

### Requirement: Freshness delay detection

시스템은 current profile이 `measured`일 때 `freshness_age = current.observed_at - current.freshness_at`을 계산하고 `freshness_max_age_minutes` 이상이면 `freshness_delay`를 생성해야 한다(SHALL). 판정 기준은 current age다(MUST). `unavailable` 상태는 freshness incident를 만들거나 다른 탐지 규칙을 막아서는 안 된다(MUST NOT). Evidence는 `observed_at`, `freshness_at`, `freshness_status`, `freshness_age_minutes`, `max_age_minutes`를 포함해야 한다(SHALL).

#### Scenario: Age at exact max-age boundary

- **GIVEN** current freshness timestamp가 `observed_at`보다 configured max age만큼 과거일 때
- **WHEN** profile detection을 실행할 때
- **THEN** `freshness_delay` incident와 exact age/threshold evidence를 생성해야 한다.

#### Scenario: Age below max-age boundary

- **GIVEN** current freshness age가 configured max age보다 작을 때
- **WHEN** profile detection을 실행할 때
- **THEN** `freshness_delay` incident를 생성해서는 안 된다.

#### Scenario: Unchanged timestamp becomes stale

- **GIVEN** baseline과 current의 `freshness_at`이 같지만 current `observed_at` 기준 age가 max age 이상일 때
- **WHEN** profile detection을 실행할 때
- **THEN** baseline과의 timestamp 차이가 없어도 `freshness_delay` incident를 생성해야 한다.

#### Scenario: Unavailable freshness measurement

- **GIVEN** current profile의 freshness status가 `unavailable`일 때
- **WHEN** profile detection을 실행할 때
- **THEN** freshness measurement가 fresh하다고 보고하거나 `freshness_delay` incident를 생성해서는 안 된다.
- **AND** row count, null rate와 schema detection은 정상적으로 계속되어야 한다.

### Requirement: Incident and evidence linkage

탐지된 각 incident는 같은 detection result에서 생성된 최소 하나의 evidence를 참조해야 한다(SHALL).

#### Scenario: Evidence linkage

- **WHEN** detector가 incident를 생성할 때
- **THEN** incident evidence reference는 함께 반환된 evidence identity와 일치해야 한다.
