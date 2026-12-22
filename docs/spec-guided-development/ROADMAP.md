# SDD 확장 로드맵

Completed Local SDD Foundation — see [README.md](../../skills/spec-guided-development/README.md).

## Future Optional Expansion Track

운영 중 정책 근거를 여러 서비스에서 조회하거나 애플리케이션 배포와 별개로 규칙을 바꿔야 할 때 선택한다. 두 트랙은 독립적으로 도입할 수 있다. 로컬 개발과 검증은 계속 오프라인에서 실행할 수 있어야 한다.

### Operational Read-Only Spec Hub · JSON / DB / API / MCP

승인된 Git 버전에서 정본, 지식 기록, 문서 의존성, 검증 결과를 읽어 불변 JSON 묶음으로 발행한다. 묶음에는 문서 ID, 커밋, 명세 해시와 승인 버전을 붙인다. 검색량이 늘면 DB에 색인을 만들고 API와 MCP에는 버전별 조회 및 근거 추적 기능만 노출한다.

CRM 동의 기준을 조회하는 상담원은 해당 거래에 적용된 정책 버전과 근거를 함께 볼 수 있어야 한다. 색인은 같은 JSON에서 재구축할 수 있어야 하며, 다른 버전의 근거가 섞이는지 검사한다.

### Multi-Repo / MSA Federation · Contract Export/Import + Root SDD Index

서비스별 리포지토리가 분리된 MSA·이벤트 드리븐 환경에서는 **계약 Export/Import**와 **Root SDD(Federated Index)**를 결합해 확장한다.

- **각 서비스 리포(Export/Import):** Producer 리포는 승인된 API·이벤트 계약(스키마, 버전, SHA-256, 핵심 규칙 요약)을 불변 매니페스트로 내보내고, Consumer 리포는 이를 읽기 전용 외부 `depends_on`으로 고정(pin)해 로컬·오프라인 검증과 버전 드리프트 감지를 유지한다.
- **Root SDD 인덱스(양방향 참조 그래프):** 단순 Import만으로는 Producer가 자신을 구독·호출하는 타 리포 소비자를 역추적할 수 없다. Root SDD는 사람이 직접 편집하는 거대 스펙이 아니라, 각 MSA 리포가 CI 시점에 발행한 Export 매니페스트를 자동 집계해 `Producer -> Contract -> Consumer` DAG(링크드 그래프)를 유지하는 읽기 전용 색인으로 둔다. 이로써 수동 동기화 충돌 없이 서비스 간 양방향 영향도(`impact`)와 순환·구버전 참조를 탐지한다.

### Runtime Policy Track · GoRules JDM

결정이 자주 바뀌는 도메인에서 순수 계산과 분기 규칙을 선택해 GoRules JDM으로 내보낸다. CRM의 연락 허용 여부, 광고의 노출 자격, 가격 책정의 할인율이 대상이다. 동의 내역 저장, 광고 예산 차감, 주문 금액 확정은 애플리케이션 트랜잭션이 담당한다.

배포 전에 경계값과 고정 사례, 시드가 있는 차동 입력으로 IR과 JDM 결과를 대조한다. 불일치가 있으면 배포를 중단한다. 별도 CI/CD 승인을 거친 버전만 내장 엔진이나 결정 서비스에서 사용한다. 요청별로 `rule_version`과 `spec_sha256`을 고정하고 이전 승인 버전으로 복귀하는 절차를 검증한다.

## 세 가지 아키텍처 제약

1. **Unidirectional Write Authority** — 승인된 Git 정본에서 발행물과 운영 조회 계층으로만 변경을 전달한다. 허브, MCP, 정책 엔진에서 정본으로 역기록하는 경로를 두지 않는다.
2. **Local Cache Fallback** — 마지막으로 검증한 버전을 로컬에 보관한다. 장애 시 해시와 유효기간을 확인하고, 사용 가능한 버전이 없으면 도메인별로 정한 중단 또는 제한 동작을 따른다.
3. **Policy vs Transaction DB separation** — 정책 저장소 권한과 거래 DB 쓰기 권한을 분리한다. 정책은 입력에 대한 결정을 반환하고, 서비스가 거래 직전 상태를 다시 확인하여 동시성·중복 처리·롤백을 책임진다.
