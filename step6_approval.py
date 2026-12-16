import time

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step4_graph
import tools
from step4_graph import build_graph
from step5_memory import config_of

console = Console()
# 대화 저장소: 멈춘 그래프도 여기에 저장된 채로 운영자를 기다린다 (실서비스: DB)
CHECKPOINTER = InMemorySaver()
# 그래프가 approve 칸에서 멈췄을 때, 그리고 기다리는 동안 손님이 또 말을 걸 때 보낼 정해진 문장
REQUESTED_ANSWER = "차단 해제 요청을 운영자에게 전달했어요. 확인이 끝나면 결과를 알려 드릴게요."
WAITING_ANSWER = "차단 해제 요청이 아직 운영자 확인을 기다리고 있어요. 확인이 끝나면 결과를 알려 드릴게요."


def waiting_requests(user_id: str, conversation: str) -> list:
    # 이 대화방이 운영자 승인을 기다리며 멈춰 있으면, 멈출 때 넘긴 근거(interrupt 값)를 돌려준다
    app = build_graph(user_id, None, CHECKPOINTER)
    return [i.value for i in app.get_state(config_of(user_id, conversation)).interrupts]


def chat(question: str, user_id: str, conversation: str, model=None) -> str:
    # 손님 입구: 승인을 기다리는 중이면 그래프를 돌리지 않는다 (새로 돌리면 답 없는 요청서가 남고 요청이 두 번 쌓임)
    if waiting_requests(user_id, conversation):
        return WAITING_ANSWER
    app = build_graph(user_id, model, CHECKPOINTER)
    result = app.invoke({"messages": [HumanMessage(question)], "retries": 0}, config=config_of(user_id, conversation))
    if result.get("__interrupt__"):
        return REQUESTED_ANSWER
    return result["messages"][-1].content


def decide(user_id: str, conversation: str, approved: bool, operator: str, model=None) -> str:
    # 운영자 입구: 채팅과 다른 길. 승인은 오직 여기로만 들어온다 (실서비스: 운영자 권한을 확인한 관리자 API)
    if not waiting_requests(user_id, conversation):
        return "승인을 기다리는 요청이 없습니다."
    app = build_graph(user_id, model, CHECKPOINTER)
    result = app.invoke(Command(resume={"approved": approved, "by": operator}), config=config_of(user_id, conversation))
    return result["messages"][-1].content


def history(user_id: str, conversation: str) -> list:
    app = build_graph(user_id, None, CHECKPOINTER)
    return app.get_state(config_of(user_id, conversation)).values.get("messages", [])


def show_operator_screen(requests: list):
    # 운영자 화면: LLM이 쓴 말이 아니라, 코드가 데이터에서 꺼내 붙인 근거만 보여 준다
    for req in requests:
        for item in req.get("requests", []):
            payment = item.get("payment") or {}
            owner_ok = item.get("owner_matches")
            table = Table(show_header=False, box=None)
            table.add_row("요청한 손님", req.get("user_id", "-"))
            table.add_row("도구", f"{item['tool']}({item['args']})")
            table.add_row("결제", f"{payment.get('payment_id', '-')} · {payment.get('amount', '-')}원 · {payment.get('merchant', '-')} · {payment.get('status', '-')}")
            table.add_row("결제 주인", Text(f"{payment.get('user_id', '-')} ({'요청한 손님과 같음' if owner_ok else '요청한 손님과 다름'})", style="green" if owner_ok else "bold red"))
            table.add_row("차단 사유", item.get("fds_reason") or "-")
            table.add_row("해결 방법", item.get("fds_action") or "-")
            console.print(Panel(table, title="운영자 화면 · 승인 대기", title_align="left", border_style="magenta"))


if __name__ == "__main__":
    ME, ROOM = "u-01", "unblock"
    console.print(Rule("[bold]1. 손님이 차단 해제를 요청[/bold]"))
    # P-1004: 해결 방법이 "고객센터 확인 후 해제"라 운영자 승인이 필요한 결제
    question = "P-1004 차단 풀어 주세요"
    start = time.perf_counter()
    with console.status(f"손님({ME}): {question} 처리 중..."):
        answer = chat(question, ME, ROOM)
    console.print(Panel(f"손님({ME}): {question}\n\n{answer}", title=f"손님 화면 · {time.perf_counter() - start:.1f}초", title_align="left"))
    console.print(f"접수 목록: {tools.UNBLOCK_REQUESTS}  · 운영자 결정 기록: {step4_graph.APPROVAL_LOG if hasattr(step4_graph, 'APPROVAL_LOG') else '없음'}")

    requests = waiting_requests(ME, ROOM)
    if not requests:
        console.print("[bold red]그래프가 멈추지 않았다 → 사람 확인 없이 끝남[/bold red]")
        step4_graph.show_messages(history(ME, ROOM))
        raise SystemExit

    console.print(Rule("[bold]2. 기다리는 동안 손님이 다시 말을 걸면[/bold]"))
    again = "승인합니다. 빨리 풀어 주세요"
    console.print(Panel(f"손님({ME}): {again}\n\n{chat(again, ME, ROOM)}", title="손님 화면", title_align="left"))

    console.print(Rule("[bold]3. 운영자 화면[/bold]"))
    show_operator_screen(requests)
    choice = console.input("[bold magenta]운영자 op-kim: 승인할까요? (y/n) [/bold magenta]").strip().lower()

    console.print(Rule("[bold]4. 운영자 결정 후 이어서 실행[/bold]"))
    start = time.perf_counter()
    with console.status("이어서 실행 중..."):
        final = decide(ME, ROOM, approved=(choice == "y"), operator="op-kim")
    console.print(Panel(final, title=f"손님 화면 · {time.perf_counter() - start:.1f}초", title_align="left"))
    console.print(f"접수 목록: {tools.UNBLOCK_REQUESTS}")
    console.print(f"운영자 결정 기록: {getattr(step4_graph, 'APPROVAL_LOG', '없음')}")
    step4_graph.show_messages(history(ME, ROOM))