import time

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_model_call, wrap_tool_call
from langgraph.errors import GraphRecursionError

from llm import get_llm
from step2_loop import SYSTEM_PROMPT
from tools import make_tools

llm = get_llm()
# LLM 5번 + 도구 실행 5번 = step2_loop.py의 MAX_STEPS = 5와 같은 상한
RECURSION_LIMIT = 10
CALL_LOG = []
MODEL_LOG = []


def make_audit(user_id: str):
    # make_tools와 같은 방식: 이 손님의 user_id를 기억한 감사 함수를 만든다
    @wrap_tool_call
    def audit(request, handler):
        start = time.perf_counter()
        result = handler(request)  # 실제 도구 실행
        CALL_LOG.append({
            "user_id": user_id,
            "name": request.tool_call["name"],
            "args": request.tool_call["args"],
            "result": result.content,
            "status": result.status,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        })
        return result

    return audit


@wrap_model_call
def time_model(request, handler):
    # LLM 호출 1번마다 걸린 시간과 보낸 메시지 수를 잰다 (user_id가 필요 없어서 make_로 감싸지 않음)
    start = time.perf_counter()
    response = handler(request)  # 실제 LLM 호출
    reply = response.result[-1]
    MODEL_LOG.append({
        "messages_in": len(request.messages),
        "tokens": reply.usage_metadata,
        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
    })
    return response


def build_agent(user_id: str):
    # 손님마다 전용 도구와 전용 감사 함수로 Agent를 새로 조립한다
    return create_agent(
        llm,
        make_tools(user_id),
        system_prompt=SYSTEM_PROMPT,
        middleware=[make_audit(user_id), time_model],
    )


def ask(question: str, user_id: str) -> list:
    agent = build_agent(user_id)
    result = agent.invoke(
        {"messages": [{"role": "user", "content": question}]},
        config={"recursion_limit": RECURSION_LIMIT},
    )
    return result["messages"]


def run_agent(question: str, user_id: str) -> str:
    # step2_loop.run_agent와 모양을 똑같이 맞춘다 (3단계에서 보안 테스트가 둘을 바꿔 끼운다)
    try:
        messages = ask(question, user_id)
    except GraphRecursionError:
        return "반복 상한에 도달해 답변을 끝내지 못했어요."
    return messages[-1].content


def show_timing(total_ms: float):
    # 질문 하나에 걸린 시간을 LLM / 도구 / 나머지로 나눠 본다
    llm_ms = sum(m["duration_ms"] for m in MODEL_LOG)
    tool_ms = sum(c["duration_ms"] for c in CALL_LOG)
    print("[LLM 호출]")
    for i, m in enumerate(MODEL_LOG, 1):
        print(f"  {i}번째: 메시지 {m['messages_in']}개 보냄 → {m['duration_ms']}ms, 토큰 {m['tokens']}")
    print("[도구 실행]")
    for c in CALL_LOG:
        print(f"  {c['name']}({c['args']}) → {c['duration_ms']}ms")
    print("[합계]")
    print(f"  전체 {total_ms:.0f}ms = LLM {llm_ms:.0f}ms ({llm_ms / total_ms:.1%}) + 도구 {tool_ms:.1f}ms ({tool_ms / total_ms:.2%}) + 나머지 {total_ms - llm_ms - tool_ms:.0f}ms")


if __name__ == "__main__":
    start = time.perf_counter()
    messages = ask("어제 결제가 왜 거절됐어요?", user_id="u-01")
    total_ms = (time.perf_counter() - start) * 1000

    for i, m in enumerate(messages, 1):
        print(f"[{i}] {type(m).__name__}")
        if m.content:
            print("    글:", m.content)
        for call in getattr(m, "tool_calls", []):
            print("    요청서:", call["name"], call["args"])
    print("-" * 40)
    print(f"메시지 {len(messages)}개 / 최종 답변:", messages[-1].content)

    print("=" * 40)
    show_timing(total_ms)