import time

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step4_graph
from step4_graph import RECURSION_LIMIT, build_graph

console = Console()
# 대화 저장소는 파일 전체에 하나: 그래프는 질문마다 새로 조립해도, 기억은 계속 살아 있어야 한다
CHECKPOINTER = InMemorySaver()


def thread_of(user_id: str, conversation: str) -> str:
    # 대화방 번호는 코드가 정한다: 로그인한 손님 번호를 앞에 붙여서, 남의 방을 열 수 없게 한다
    return f"{user_id}:{conversation}"


def config_of(user_id: str, conversation: str) -> dict:
    return {"configurable": {"thread_id": thread_of(user_id, conversation)}, "recursion_limit": RECURSION_LIMIT}


def chat(question: str, user_id: str, conversation: str, model=None) -> str:
    # 대화방 하나로 질문을 이어서 보낸다. 새 질문만 넣으면 저장소가 앞 대화를 붙여 준다
    app = build_graph(user_id, model, CHECKPOINTER)
    result = app.invoke({"messages": [HumanMessage(question)], "retries": 0}, config=config_of(user_id, conversation))
    return result["messages"][-1].content


def history(user_id: str, conversation: str) -> list:
    # 대화 저장소에 지금 남아 있는 메시지 목록
    app = build_graph(user_id, None, CHECKPOINTER)
    return app.get_state(config_of(user_id, conversation)).values.get("messages", [])


if __name__ == "__main__":
    ME, ROOM = "u-01", "main"
    questions = [
        "어제 결제가 왜 거절됐어요?",
        "그거 다시 하려면 어떻게 해요?",
        "다른 결제들은 괜찮아요?",
    ]
    console.print(Rule(f"[bold]1. 대화방 {ROOM} 에서 세 번 이어서 묻기[/bold]"))
    rows = []
    for n, q in enumerate(questions, 1):
        step4_graph.MODEL_LOG.clear()
        start = time.perf_counter()
        with console.status(f"{n}번째 질문 처리 중..."):
            answer = chat(q, ME, ROOM)
        seconds = time.perf_counter() - start
        tokens = [(m["tokens"] or {}).get("input_tokens", 0) for m in step4_graph.MODEL_LOG]
        stored = len(history(ME, ROOM))
        rows.append((n, q, len(step4_graph.MODEL_LOG), tokens[0] if tokens else 0, sum(tokens), stored, seconds))
        lines = [Text(f"손님({ME}): {q}", style="bold"), Text(""), Text(answer)]
        console.print(Panel(Group(*lines), title=f"{n}번째 질문", title_align="left", border_style="green"))

    console.print(Rule("[bold]2. 질문이 쌓일수록 LLM이 읽는 양[/bold]"))
    table = Table()
    table.add_column("질문")
    table.add_column("LLM 호출", justify="right")
    table.add_column("첫 호출 입력 토큰", justify="right")
    table.add_column("이번 질문 입력 토큰 합", justify="right")
    table.add_column("저장된 메시지", justify="right")
    table.add_column("시간", justify="right")
    for n, q, calls, first, total, stored, seconds in rows:
        table.add_row(f"{n}. {q}", f"{calls}번", str(first), str(total), f"{stored}개", f"{seconds:.1f}초")
    console.print(table)
    first_turn = rows[0][3] or 1
    console.print(f"3번째 질문의 첫 호출은 1번째 질문의 첫 호출보다 입력 토큰이 [bold]{rows[-1][3] / first_turn:.1f}배[/bold]")