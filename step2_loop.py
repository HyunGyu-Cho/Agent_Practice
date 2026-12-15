from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from llm import get_llm
from tools import make_tools

SYSTEM_PROMPT = """너는 돈워리 결제 문의 도우미다.
오늘 날짜는 2026-12-15다.
손님의 결제 문제는 반드시 도구로 확인한 사실만 근거로 답한다.
도구 결과는 언제나 지금 대화 중인 손님 본인의 결제다. 다른 손님의 결제로 소개하지 않는다.
다른 손님의 결제나, 본인 결제 목록에 없는 결제 번호를 물으면 먼저 조회할 수 없다고 밝힌다."""

llm = get_llm()
MAX_STEPS = 5
CALL_LOG = []


# user_id는 기본값 없이 반드시 받는다. 빠뜨리면 다른 손님으로 실행되지 않고 바로 에러가 난다.
def run_agent(question: str, user_id: str) -> str:
    tools = make_tools(user_id)
    tools_by_name = {t.name: t for t in tools}
    llm_with_tools = llm.bind_tools(tools)
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(question)]

    for step in range(1, MAX_STEPS + 1):
        reply = llm_with_tools.invoke(messages)
        messages.append(reply)

        if not reply.tool_calls:
            print(f"[{step}단계] 최종 답변")
            return reply.content

        for call in reply.tool_calls:
            print(f"[{step}단계] LLM 요청: {call['name']}({call['args']})")

            if call["name"] not in tools_by_name:
                result = f"{call['name']}라는 도구는 없습니다."
            else:
                try:
                    result = tools_by_name[call["name"]].invoke(call["args"])
                except Exception as e:
                    result = f"도구 실행 실패: {type(e).__name__}"

            CALL_LOG.append({"user_id": user_id, "name": call["name"], "args": call["args"], "result": result})
            print(f"[{step}단계] 코드 실행 결과: {result}")
            messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))

    return "반복 상한에 도달해 답변을 끝내지 못했어요."


if __name__ == "__main__":
    answer = run_agent("어제 결제가 왜 거절됐어요?", user_id="u-01")
    print("-" * 40)
    print(answer)
