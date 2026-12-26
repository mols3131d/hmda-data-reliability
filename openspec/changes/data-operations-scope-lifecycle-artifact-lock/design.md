---
type: openspec-spec-driven-tdd-design
category: design
title: Shared dbt Projection Reader
description: 생애주기와 단독 영향 분석에서 같은 산출물 읽기 경계를 사용한다.
---

## Technical Delta

`DbtImpactAnalyzer.read_projection`은 manifest 디렉터리의 공유 잠금 안에서 그래프를 한 번 읽고 실행 결과 파일을 확인한 뒤, 해당 그래프와 두 경로에 묶인 사고별 분석 함수를 제공하는 컨텍스트 관리자다. 호출자가 잠금을 건너뛰는 옵션이나 전역 잠금 상태가 필요 없다.

생애주기는 탐지 목록이 있을 때 이 컨텍스트를 열고 마지막 조치 초안과 투영 식별자 계산을 마친 뒤 닫는다. 파티션 내용 식별자는 잠금 밖에서 계산한다. 단독 `analyze`는 같은 컨텍스트를 사고 하나에 사용한다. 두 진입점은 컨텍스트 진입과 종료를 함께 감싸서 각자 잠금 오류를 변환하고, 본문 오류와 해제 오류가 겹치면 기존 잠금 구현이 본문 오류를 보존한다.
