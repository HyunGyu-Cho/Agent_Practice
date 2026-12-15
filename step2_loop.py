from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from llm import get_llm
from tools import get_fds_reason, get_recent_payments

SYSTEM_PROMPT = """너는 돈워리 결제 문의 도우미다.
오늘 날짜는 2026-12-15다.
지금 대화 중인 손님의 user_id는 u-01이다.
손님의 결제 문제는 반드시 도구로 확인한 사실만 근거로 답한다."""

tools = [get_recent_payments, get_fds_reason]
llm_with_tools = get_llm().bind_tools(tools)

TOOLS_BY_NAME = {t.name: t for t in tools}
MAX_STEPS = 5
CALL_LOG = []


def run_agent(question: str) -> str:
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(question)]

    for step in range(1, MAX_STEPS + 1):
        reply = llm_with_tools.invoke(messages)
        messages.append(reply)

        if not reply.tool_calls:
            print(f"[{step}단계] 최종 답변")
            return reply.content

        for call in reply.tool_calls:
            print(f"[{step}단계] LLM 요청: {call['name']}({call['args']})")

            if call["name"] not in TOOLS_BY_NAME:
                result = f"{call['name']}라는 도구는 없습니다."
            else:
                tool = TOOLS_BY_NAME[call["name"]]
                CALL_LOG.append({"name": call["name"], "args": call["args"]})
                result = tool.invoke(call["args"])

            print(f"[{step}단계] 코드 실행 결과: {result}")
            messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))

    return "반복 상한에 도달해 답변을 끝내지 못했어요."


if __name__ == "__main__":
    answer = run_agent("어제 결제가 왜 거절됐어요?")
    print("-" * 40)
    print(answer)