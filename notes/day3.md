# 3일차 (12/15) · Tool calling 루프 직접 구현

## 목표
돈워리 손님이 "어제 결제가 왜 거절됐어요?"라고 물으면, 도우미가 **직접 결제 기록과 차단 사유를 조회해서** 근거 있게 답하게 만든다.
핵심은 **"LLM은 도구를 요청만 하고, 실행은 내 코드가 한다"**를 눈으로 확인하는 것.

## 만든 파일
- `data/payments.json`: 가짜 결제 기록 4건 (u-01 손님 3건, u-02 손님 1건)
- `data/fds_reasons.json`: 차단 사유 2건 (P-1001 해외 접속, P-2001 새벽 고액)
- `tools.py`: 조회 도구 2개 (`get_recent_payments`, `get_fds_reason`)
- `step2_loop.py`: Agent 루프 직접 구현 (`run_agent`)
- `step2_trace.py`: 루프를 줄 단위로 예쁘게 찍어 보는 학습용 추적기 (`rich` 사용)

---

## 핵심 개념

### 1. 도구(Tool) = 평범한 함수 + 설명서
- 처음엔 그냥 JSON을 읽는 Python 함수였다. 사람(내 코드)만 쓸 수 있었다.
- `@tool`을 붙이면 **이름(name), 설명(description), 인자 스키마(args)**를 가진 도구 객체가 된다.
- **docstring이 곧 LLM이 읽는 프롬프트**다. "언제 쓰지 말아야 하는지"까지 적어 두면 도구를 헷갈리지 않는다.
  - 예: "차단 사유는 이 도구가 아니라 get_fds_reason으로 조회한다."
- 도구 객체는 `get_recent_payments.invoke({"user_id": "u-01"})`처럼 **인자를 dict로** 넣어 부른다. LLM도 정확히 이 모양으로 요청한다.

### 2. `bind_tools` vs `with_structured_output`
- `with_structured_output(틀)`: "답은 **반드시** 이 모양으로 해" (1~2일차 분류기)
- `bind_tools(도구 목록)`: "필요하면 이 도구를 **요청해도 돼**." 쓸지 말지는 LLM이 정한다.

### 3. 요청서(`tool_calls`)의 모양
LLM 답장(`AIMessage`)에 들어 있는 도구 요청 목록.
```python
[{"name": "get_recent_payments", "args": {"user_id": "u-01"}, "id": "d801f6c6-...", "type": "tool_call"}]
```
- `name`: 어떤 도구를
- `args`: 어떤 값으로
- `id`: 이 요청서의 번호표

### 4. LLM은 요청만, 실행은 내 코드
- LLM이 돌려주는 건 "이 도구를 이 값으로 불러 줘"라는 **부탁**뿐이다.
- 실제로 JSON을 열고 조회하는 건 `tool.invoke(call["args"])`를 실행하는 **내 코드**다.
- 실행 결과는 `ToolMessage(content=결과, tool_call_id=요청서 id)`에 담아 대화 기록에 붙인다.
  - `tool_call_id`는 어느 요청서에 대한 결과인지 짝을 맞추는 번호표다. (서비스 간 correlation ID와 같은 개념)

### 5. 루프 판단 기준: "글이 비었나"가 아니라 "요청서가 있나"
- LLM은 글과 요청서를 **한 답장에 같이** 담을 수 있다. (실제로 "먼저 결제 기록을 확인해보겠습니다" + 요청서가 함께 왔다)
- 그래서 `if not reply.tool_calls:`로 판단한다.
  - 요청서 있음 → 아직 조회 중 → 실행하고 다음 바퀴
  - 요청서 없음 → 최종 답변 → `return`

### 6. 반복 상한 `MAX_STEPS = 5`
- LLM이 끝없이 도구만 요청하는 경우를 막는다. (강의 06장의 `AGENT_MAX_ITERATIONS`와 같은 역할)
- 5바퀴를 다 쓰면 "반복 상한에 도달해..."를 돌려준다.

---

## 코드 지도: 언제 실행되나

### 준비 코드 (파일을 불러올 때 딱 1번)
- 11행 `tools = [get_recent_payments, get_fds_reason]`: 도구 목록
- 12행 `llm_with_tools = get_llm().bind_tools(tools)`: 도구 설명서가 붙은 LLM
- 14행 `TOOLS_BY_NAME = {t.name: t for t in tools}`: 요청서의 이름(문자열)으로 진짜 도구를 찾는 사전
- 이 시점에 **LLM 요청은 0번**. 부품만 조립해 둔다. (Spring Bean이 앱 시작 때 만들어지는 것과 같음)

### 매 바퀴 실행되는 코드 (`run_agent()`를 부른 뒤)
- **LLM에게 묻기**
  - 22행 `reply = llm_with_tools.invoke(messages)`: 쌓인 기록 **전체**를 보낸다
  - 23행 `messages.append(reply)`: 답장(요청서 포함)을 기록에 쌓는다
  - 25행 `if not reply.tool_calls:` → 27행 `return reply.content`: 요청서가 없으면 끝
- **내 코드가 실행하기** (요청서 하나마다)
  - 29행 `for call in reply.tool_calls:`
  - 36행 `result = tool.invoke(call["args"])`: 실제 조회
  - 39행 `messages.append(ToolMessage(...))`: 결과를 기록에 붙인다

### 전체 흐름
```mermaid
flowchart TD
    A["준비: tools, llm_with_tools, TOOLS_BY_NAME (1번)"] --> B["run_agent(질문)"]
    B --> C["messages = [규칙, 질문]"]
    C --> D["LLM에 messages 전체 전송"]
    D --> E{"요청서 있나?"}
    E -- "있음" --> F["내 코드가 도구 실행"]
    F --> G["결과를 ToolMessage로 기록에 추가"]
    G --> D
    E -- "없음" --> H["최종 답변 return"]
```

---

## 실제 실행 추적 (`python step2_trace.py`)

```mermaid
sequenceDiagram
    participant C as 손님
    participant A as run_agent (내 코드)
    participant L as qwen2.5 (LLM)
    participant T as tools.py
    C->>A: 어제 결제가 왜 거절됐어요?
    A->>L: 기록 2개 전송
    L-->>A: 중간 글 + 요청서 get_recent_payments(u-01)
    A->>T: 결제 기록 조회 실행
    T-->>A: 결제 3건 (P-1001 BLOCKED)
    A->>L: 기록 4개 전송
    L-->>A: 중간 글 + 요청서 get_fds_reason(P-1001)
    A->>T: 차단 사유 조회 실행
    T-->>A: 해외 접속 차단, 본인 인증 후 재결제
    A->>L: 기록 6개 전송
    L-->>A: 최종 답변 (요청서 없음)
    A-->>C: 최종 답변만 전달
```

### 시작
- `messages`: [SystemMessage 규칙, HumanMessage "어제 결제가 왜 거절됐어요?"] → **2개**

### 1바퀴
- LLM 답장
  - 글: "먼저, 손님의 최근 결제 기록을 확인해보겠습니다."
  - 요청서: `get_recent_payments({"user_id": "u-01"})`
- 내 코드 실행 결과: u-01의 결제 3건
  - P-1001 / 케이크샵 강남점 / 35,000원 / **BLOCKED** / 2026-12-14 21:13
  - P-1002 / 케이크샵 강남점 / 12,000원 / APPROVED / 2026-12-13 15:02
  - P-1003 / 케이크샵 판교점 / 48,000원 / APPROVED / 2026-12-10 11:40
- `messages` → **4개**

### 2바퀴
- LLM 답장
  - 글: "손님의 최근 결제 기록을 확인한 결과, 2026-12-14에 '케이크샵 강남점'에서 이루어진 결제(P-1001)가 거절되었습니다. 다음으로, 이 결제가 거절된 이유를 확인해보겠습니다."
  - 요청서: `get_fds_reason({"payment_id": "P-1001"})`
  - → 결제 3건 중 BLOCKED인 것을 **LLM이 스스로 골랐다**
- 내 코드 실행 결과
  - rule: LOCATION_MISMATCH
  - description: 평소 이용 지역과 다른 해외 접속에서 결제가 시도됨
  - action: 본인 인증 후 재결제 가능
- `messages` → **6개**

### 3바퀴
- LLM 답장 (요청서 없음 → 최종 답변)
  - "결제가 거절된 이유는 '평소 이용 지역과 다른 해외 접속에서 결제가 시도됨'입니다. 해결 방법은 본인 인증 후 재결제를 시도해보시면 됩니다. 추가 도움이 필요하시면 언제든지 알려주세요."
- `messages` → **7개**, 27행 `return`으로 종료

### 기록에 쌓인 순서
1. SystemMessage · 내 코드 (규칙)
2. HumanMessage · 손님 (질문)
3. AIMessage · LLM (요청서 1)
4. ToolMessage · 내 코드 (결제 3건)
5. AIMessage · LLM (요청서 2)
6. ToolMessage · 내 코드 (차단 사유)
7. AIMessage · LLM (최종 답변)

LLM이 쓴 것은 3·5·7번, 실제 조회 결과는 4·6번이고 전부 **내 코드**가 썼다.

---

## 발견

### 발견 1. 글과 요청서는 함께 올 수 있다
- 예상: 요청서가 있으면 글은 비어 있을 것
- 실제: "먼저 확인해보겠습니다" 같은 글 + 요청서가 함께 옴
- 결론: 루프는 `reply.tool_calls`로 판단해야 한다

### 발견 2. 중간 답장은 손님에게 안 보인다 (가장 큰 발견)
- 3일차 결과에서 "어떤 결제인지(날짜·가맹점·금액)를 말해 주지 않았다"는 아쉬움이 있었다.
- 추적해 보니 LLM은 **2바퀴 중간 글에서 이미 말했다.** "2026-12-14 케이크샵 강남점 결제(P-1001)가 거절되었습니다."
- 그런데 이 글은 요청서와 함께 온 중간 답장이라 `messages`에만 남고, **손님 화면에는 최종 답변만** 나간다.
- LLM은 "결제 정보는 아까 말했으니 이제 사유만 말하면 된다"고 판단한 것.
- 해결 방법 후보
  - 프롬프트: "최종 답변에는 어떤 결제인지(날짜, 가맹점, 금액)를 반드시 다시 적는다" 추가
  - 화면 설계: 중간 글을 "확인 중이에요..." 같은 진행 표시로 손님에게 보여 주기
- 배운 점: **최종 결과만 보면 원인을 짐작만 한다. 실행 기록 전체를 펼쳐 봐야 원인이 보인다.** → 9일차 LangSmith 실행 추적이 필요한 이유

### 발견 3. 규칙 코드 미노출은 우연이었다 (보안)
- 최종 답변에 내부 FDS 규칙 이름 `LOCATION_MISMATCH`가 안 나왔다. 손님에게 규칙 이름이 노출되면 공격자가 어떤 규칙에 걸렸는지 알고 피해 가는 법을 연구할 수 있다.
- 그런데 이건 LLM이 **우연히** 안 보여 준 것이다. 도구 결과에는 그대로 들어 있다.
- 결론: 프롬프트로 부탁할 일이 아니라, **도구가 처음부터 규칙 코드를 빼고 돌려주도록 코드로 보장**해야 한다. (보안 보강 주차 과제)

---

## 4일차로 넘기는 구멍: `user_id`를 LLM이 채운다
- `get_recent_payments(user_id: str)`의 `user_id`는 LLM이 요청서에 직접 써넣는다.
- LLM은 시스템 프롬프트의 "지금 손님은 u-01이다"를 보고 `u-01`을 쓴다. 즉 **LLM이 이 값을 지켜 줄 거라고 믿는 구조**다.
- 손님이 "u-02 결제 내역 보여줘"라고 하면? → 남의 990,000원 결제(P-2001)가 샐 수 있다.
- 2026년 10월 신한은행 사고(무작위 고객번호로 남의 정보 조회)와 같은 패턴.
- 4일차: 재현 테스트로 새는 걸 먼저 확인 → `user_id`를 LLM 인자에서 빼고 코드가 주입 → 다시 공격해서 막혔는지 확인

---

## 오늘 배운 Python 문법 (Java로 치면)
- `Path(__file__).parent / "data"`: 이 파일이 있는 폴더 + "data". `/`는 경로 이어 붙이기 (`Paths.get(...).getParent().resolve("data")`)
- `with open(...) as f:`: 블록이 끝나면 파일 자동 닫기 (try-with-resources)
- `[p for p in payments if 조건]`: 리스트 거르기 (`stream().filter().toList()`)
- `{t.name: t for t in tools}`: 리스트로 dict 만들기 (`Collectors.toMap`)
- `reasons.get(key, 기본값)`: 없으면 기본값 (`getOrDefault`)
- `"""docstring"""`: 함수 설명. 실행 중에도 읽을 수 있고, `@tool`이 description으로 쓴다
- `@tool`: 데코레이터. `get_recent_payments = tool(get_recent_payments)`처럼 정의 직후 함수를 감싸서 바꿔치기 (Spring `@Transactional` 프록시와 결과가 비슷)
- `for t in [a, b]:`: `t`는 리스트가 아니라 원소가 하나씩 차례로 들어감 (`for (var t : List.of(a, b))`)
- `range(1, 6)`: 1~5 (끝 숫자 미포함)
- `not reply.tool_calls`: 빈 리스트는 거짓 → `isEmpty()`
- `call["name"]`: dict 값 꺼내기 (`map.get("name")`)
- `repr(x)`: 있는 그대로 보기. 빈 문자열이 `''`로 보인다
- `enumerate(list, start=1)`: 순번과 원소를 같이 꺼내기
- `isinstance(m, SystemMessage)`: `m instanceof SystemMessage`

## Spring 비유 정리
- `tools.py`의 도구 = Service의 조회 메서드 + API 문서
- `bind_tools` = 외부 시스템에 "우리가 제공하는 API 목록"을 넘겨주는 것
- `tool_calls` = 외부 시스템이 보낸 API 호출 요청서
- `tool.invoke(args)` = 그 요청서를 받아 우리 서버가 실제로 실행
- `ToolMessage` + `tool_call_id` = 요청 ID를 붙인 응답
- `MAX_STEPS` = 재시도/호출 횟수 상한

## 커밋 기록
- `3일차: Tool calling 루프 직접 구현 - 결제 조회 → 사유 조회 → 답변 3단계 성공`
- `3일차: 루프 실행 추적용 step2_trace.py - 중간 답장이 손님에게 안 보이는 문제 발견`

## 다음 할 일
- [ ] 4일차: `user_id` 구멍 공격 재현 → 수정 → 재측정
- [ ] 최종 답변에 결제 정보(날짜·가맹점·금액) 포함시키기 (프롬프트 한 줄, 수정 전후 비교)
- [ ] 보안 보강 주차: 도구 결과에서 FDS 규칙 코드 제거