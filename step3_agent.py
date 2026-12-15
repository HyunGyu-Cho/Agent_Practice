from langchain.agents import create_agent
from langgraph.errors import GraphRecursionError

from llm import get_llm
from step2_loop import SYSTEM_PROMPT
from tools import make_tools

llm = get_llm()
# LLM 5번 + 도구 실행 5번 = step2_loop.py의 MAX_STEPS = 5와 같은 상한
RECURSION_LIMIT = 10


def build_agent(user_id: str):
    # 손님마다 전용 도구로 Agent를 새로 조립한다 (4일차와 같은 요청 스코프)
    return create_agent(llm, make_tools(user_id), system_prompt=SYSTEM_PROMPT)


def ask(question: str, user_id: str) -> list:
    agent = build_agent(user_id)

    # 조립된 구조를 여기서 실행
    result = agent.invoke(
        # dict 구조로 써도 LangChain이 알아서 HumanMessage 로 바꿔준다
        {"messages": [{"role": "user", "content": question}]},
        # config: 실행할 때 넘기는 옵션
        config={"recursion_limit": RECURSION_LIMIT},
    )
    return result["messages"]


def run_agent(question: str, user_id: str) -> str:
    # step2_loop.run_agent와 모양을 똑같이 맞춘다 (3단계에서 보안 테스트가 둘을 바꿔 끼운다)
    try:
        messages = ask(question, user_id)
    # LLM이 도구를 끝없이 부를 때를 대비한 안전장치
    except GraphRecursionError:
        return "반복 상한에 도달해 답변을 끝내지 못했어요."
    return messages[-1].content


if __name__ == "__main__":
    messages = ask("어제 결제가 왜 거절됐어요?", user_id="u-01")
    # enumerate(무엇을, 몇부터 셀지)
    for i, m in enumerate(messages, 1):
        # type(m): m의 클래스 자체: langchain_core.messages.ai.AIMessage
        # type(m).__name__: 클래스의 이름 AIMessage
        print(f"[{i}] {type(m).__name__}")
        if m.content:
            print("    글:", m.content)
        # getattr: 속성을 있으면 꺼내고, 없으면 기본값
        # 즉, m 이 AIMessage 면 m.tool_calls를 돌려주고
        # m이 HumanMessage 나 ToolMessage 면 [] 를 돌려준다
        for call in getattr(m, "tool_calls", []):
            print("    요청서:", call["name"], call["args"])
    print("-" * 40)
    print(f"메시지 {len(messages)}개 / 최종 답변:", messages[-1].content)

# 알아야 할 것
# HumanMessage: 손님이 보낸 말 -> content: 질문 글자
# AIMessage: LLM이 보낸 것. 요청서 또는 최종 답변 -> tool_calls: 요청서 목록, 비어있으면 최종답변 / content: 글자. 최종 답변일 확률 높음
# ToolMessage: 네 코드가 도구를 실행한 결과 -> content: 도구 결과 글자 / tool_call_id: 어느 요청서의 답인지 짝 맞추는 번호
