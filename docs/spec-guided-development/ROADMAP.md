# SDD 확장 로드맵

현재 로컬 개발·CI용 SDD(얇은 거버넌스 커널 + 3축 어댑터)는 오프라인·무서버로 완결되어 있다. 현재 기능과 동작 원리는 [README.md](../../skills/spec-guided-development/README.md) 및 [ARCHITECTURE.md](ARCHITECTURE.md)를 참고한다.

이 문서는 **로컬 SDD만으로 풀 수 없는 운영·조직 규모 병목이 실제로 발생했을 때만 선택 도입하는 확장 트랙**과 그 당위성을 정의한다.

---

## 전체 지도: 로컬 완결 경계와 선택 확장 트랙

```text
  [현재 완료: Local SDD — 커널 + 3축 어댑터, 오프라인·무서버 완결]
  +----------------------------------------------------------------------+
  |  거버넌스 커널 (sdd.py · workflow.py · write_guard.py · sdd_ci.py)    |
  +----------+-----------------------+-----------------------+-----------+
             |                       |                       |
    [① 스펙 어댑터]          [② 실행·검증 어댑터]      [③ 호스트 훅 어댑터]
    sdd-ir/1·2, OpenAPI,     spec_tdd / spec_kdt /     Codex, Antigravity,
    SQL, Protobuf            adapter_argv (전 언어)    Claude, Gemini
  ========================================================================
       │  단일/모노레포 · 정책 변경 주기 ≈ 앱 배포 주기 · 개발팀 중심이면
       │  >>> 여기서 멈추는 것이 최적 (외부 서버·DB 운영비 0) <<<
       ▼
  [Future Optional Expansion Track — 실제 병목 발생 시 트랙별 독립 도입]

  (트랙 1) 운영·비개발 조회 병목 ──> Operational Read-Only Spec Hub (JSON/DB/API/MCP)
  (트랙 2) 멀티 리포·MSA 단절    ──> Multi-Repo / MSA Federation (Export/Import + Root Index)
  (트랙 3) 정책 변경 > 앱 배포   ──> Runtime Policy Track (GoRules JDM)
```

---

## 트랙별 당위성 (왜 필요한가 · 언제 도입하는가)

| 트랙 | 로컬 SDD의 한계 (문제) | 도입 시점 (Trigger) | 안 써도 되는 경우 |
|---|---|---|---|
| **1. Read-Only Spec Hub** | Git 정본 JSON은 개발·CI엔 완벽하지만 CS·CRM·운영 에이전트가 런타임에 과거 거래의 정책 버전과 근거를 조회할 수 없다. | 운영/상담/감사 계층에서 버전별 정책 근거를 실시간 조회해야 할 때 | 개발팀과 CI만 스펙을 참조할 때 |
| **2. MSA Federation** | 단일 리포 `depends_on`은 리포 경계에서 끊기며, 단순 `export`/`import`만으로는 Producer가 타 리포 소비자를 역추적할 수 없다. | 다수 리포지토리 MSA·이벤트 드리븐 구조에서 서비스 간 계약 파급을 추적해야 할 때 | 단일 리포 또는 모노레포일 때 |
| **3. Runtime Policy (JDM)** | 사전 검증 Local SDD는 순수 정책 1줄만 바꿔도 앱 전체를 빌드·재배포해야 한다. | 광고 노출·CRM 발송·프로모션 할인 등 순수 판단 규칙이 앱 배포 주기보다 훨씬 자주 바뀔 때 | 정책 변경을 일반 앱 배포와 함께 해도 될 때 |

### 트랙 1. Operational Read-Only Spec Hub · JSON / DB / API / MCP

```text
  Git 승인 커밋 ──(CI 단방향 발행)──> 불변 JSON 번들 (doc_id + commit + spec_sha256 + version)
                                          │
                                          ▼ (검색량 증가 시 같은 JSON에서 재구축)
                                    Read-Only DB 색인 ──> HTTP API / MCP (버전별 조회·근거 추적 전용)
```

- **목적:** 상담원·운영 AI 에이전트가 특정 거래 시점에 적용된 정책 버전과 결정 근거를 Git 없이 즉시 조회한다.
- **검증 원칙:** 색인은 불변 JSON 번들에서 언제든 재구축할 수 있어야 하며, 서로 다른 버전의 근거가 섞이는지 기계적으로 검사한다.

### 트랙 2. Multi-Repo / MSA Federation · Contract Export/Import + Root SDD Index

```text
  Order Repo (SDD) ──CI export(schema+ver+sha256)──┐
  Pay Repo   (SDD) ──CI export(schema+ver+sha256)──┼──> [ Root SDD (Read-Only Federated Index) ]
  Inv Repo   (SDD) ──import(pin) & CI export───────┘      └─ CI 자동 집계 DAG (양방향 impact / 구버전 탐지)
                                                             ※ 사람 수동 편집 금지 (머지 충돌·Drift 방지)
```

- **각 서비스 리포 (Export/Import):** Producer 리포는 승인된 API·이벤트 계약을 불변 매니페스트로 내보내고, Consumer 리포는 이를 읽기 전용 외부 `depends_on`으로 고정(pin)해 오프라인 로컬 검증을 유지한다.
- **Root SDD 인덱스 (양방향 참조 그래프):** 단순 Import의 역방향 조회 한계를 보완하기 위해, 각 MSA 리포가 CI 시점에 발행한 Export 매니페스트를 자동 집계해 `Producer -> Contract -> Consumer` DAG를 유지하는 읽기 전용 색인으로 둔다.

### 트랙 3. Runtime Policy Track · GoRules JDM

```text
  sdd-ir/1·2 정본 ──(경계값·고정사례·차동 검증 통과)──> GoRules JDM 번들 (rule_version + spec_sha256)
                                                          │ (별도 CI/CD 승인 후 배포)
                                                          ▼
                                                 내장 엔진 / 결정 서비스 (순수 판단만 반환)
                                                          │
                                                          ▼
                                                 애플리케이션 + 거래 DB (락·멱등성·롤백·최종 커밋)
```

- **목적:** CRM 연락 허용, 광고 노출 자격, 가격 할인율처럼 변경 빈도가 높은 순수 결정 규칙만 앱 배포와 분리해 안전하게 갱신한다.
- **검증 원칙:** 배포 전 IR과 JDM 결과를 경계값·고정 사례·시드 기반 차동 입력으로 대조해 1건이라도 불일치하면 배포를 차단하고, 요청별 `rule_version`·`spec_sha256` 고정 및 이전 승인 버전 롤백 절차를 검증한다.

---

## 세 가지 아키텍처 제약 (왜 필수인가)

```text
  1) Unidirectional Write Authority (단방향 쓰기 권한)
     Git 정본 ──────(O)──────> Hub / MCP / Root Index / GoRules
     Git 정본 <──(X 금지)───── Hub / MCP / Root Index / GoRules
     * 운영 계층에서 역기록을 허용하는 순간 Git 정본과 분열되어 SDD 신뢰가 붕괴한다.

  2) Local Cache Fallback (로컬 캐시 폴백)
     허브/인덱스 장애 ──> 마지막 검증된 로컬 번들(해시+TTL 확인) 사용 / 없으면 도메인 정책대로 fail-closed
     * 중앙 서비스 장애가 로컬 개발이나 서비스 전체 중단으로 번지지 않아야 한다.

  3) Policy vs Transaction DB Separation (판단과 거래 분리)
     정책 엔진: "할인 15% 가능" (순수 계산 결과만 반환)
     거래 DB  : 재고 락 · 중복 결제 방지 · 롤백 · 최종 커밋 책임
     * 정책 엔진에 동시성·트랜잭션 상태까지 넣으면 재현 불가능한 분산 버그가 발생한다.
```
