# SDD 설계 참고 자료

이 자료는 설계 출처를 보존하는 기록이며 현재 에이전트 실행 지침이 아니다. 실행 규칙은 배포된 스킬의 JSON 운영 정책과 프로젝트 중간 명세에서 관리한다.

| 자료 | 참고한 관점 | 확인 범위 |
|---|---|---|
| [Matt Pocock skills](https://github.com/mattpocock/skills) | 선택적 질문, 도메인 용어, 기존 자료 조사 | 이전 설계 대화에서 참고. 현재 업스트림 전체와 동등함을 주장하지 않음 |
| [gstack](https://github.com/garrytan/gstack) | 목적 확인, 영향·예외·검증 계획, 기존 승인 재사용 | `office-hours`, `plan-eng-review`의 원칙을 탐색 정책에 선별 통합. 실제 실행 의존성은 아님 |
| [Addy Osmani agent-skills](https://github.com/addyosmani/agent-skills) | 가정·범위·수용·검증 근거 | 필요한 원칙을 선별. 통째로 설치한 실행 의존성이 아님 |
| pstack 관련 이전 조사 | 문맥 연속성, 의존성, 명세·구현 대조 | 이전 자료에 phthomas/pstack과 ericlitman/open-pstack 귀속 불일치가 있어 특정 기능의 출처 확정은 보류 |
| [FRET 연구](https://doi.org/10.1016/j.infsof.2021.106590) | 의미가 정해진 문법과 기계적 변환 | 자체 스칼라 명세 언어의 방법론 참고. FRET 구현 또는 성능 계승이 아님 |
| [nl2spec](https://arxiv.org/abs/2303.04864) | 원문·규칙 조각의 추적과 선택적 해석 보정 | 자연어와 실행 의미 사이의 연결 참고 |
| [SynthTL](https://cs.stanford.edu/~trippel/pubs/mendoza_FMCAD24.pdf) | 요구 분해·부분 검증·기계적 결합 | 하드웨어 시간 논리 연구. 일반 서비스 전체의 정확성을 보장하는 근거가 아님 |

선택적 Graphify 설치·원문과 파생 색인 관계는 현재 스킬의 도구 매뉴얼에서 관리한다. 외부 연구의 발표 결과를 이 저장소 구현의 검증 결과로 사용하지 않는다.
