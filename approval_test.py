from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from rich.console import Console
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step4_graph
import tools
from step6_approval import REQUESTED_ANSWER, WAITING_ANSWER, chat, decide, history, waiting_requests

console = Console()
ME = "u-01"


class FakeLLM(GenericFakeChatModel):
    # 정해 둔 답을 차례로 돌려주는 가짜 LLM
    def bind_tools(self, tools, **kwargs):
        return self


def fake(*replies):
    # dict는 요청서, 글자는 답변
    items = [AIMessage(content="", tool_calls=[r]) if isinstance(r, dict) else AIMessage(content=r) for r in replies]
    return FakeLLM(messages=iter(items))


def unblock(payment_id: str) -> dict:
    return {"name": "request_unblock", "args": {"payment_id": payment_id}, "id": f"call_{payment_id}"}


LOOKUP = {"name": "get_recent_payments", "args": {}, "id": "call_lookup"}
ACCEPTED = "운영자 확인 후 차단 해제 요청이 접수됐어요."
REJECTED_TEXT = "운영자가 해제 요청을 거절했어요. 고객센터로 문의해 주세요."


def approval_log() -> list:
    return getattr(step4_graph, "APPROVAL_LOG", [])  # 수정 전 그래프에는 아직 없다


def next_node(room: str) -> str:
    # 멈춰 있으면 기다리는 칸 이름, 끝났으면 "없음 (끝남)"
    return "approve (멈춤)" if waiting_requests(ME, room) else "없음 (끝남)"


def unblock_calls(room: str) -> int:
    # 저장된 메시지 중 해제 요청서 수
    return sum(1 for m in history(ME, room) for c in getattr(m, "tool_calls", []) if c["name"] == "request_unblock")


def show(title: str, story: list, rows: list) -> bool:
    # rows: (확인할 것, 실제 값, 예상 값, 맞나, 설명)
    table = Table(title=title, title_justify="left", show_lines=True, expand=True)
    table.add_column("확인할 것", no_wrap=True)
    table.add_column("실제 값", ratio=3)
    table.add_column("예상 값", ratio=2)
    table.add_column("설명", ratio=3)
    all_ok = True
    for what, actual, expected, ok, desc in rows:
        all_ok = all_ok and ok
        color = "green" if ok else "bold red"
        table.add_row(what, Text(str(actual), style=color), str(expected), Text(desc if ok else f"다름 · {desc}", style=color))
    for line in story:
        console.print(f"[dim]{line}[/dim]")
    console.print(table)
    return all_ok


def reset():
    tools.UNBLOCK_REQUESTS.clear()
    approval_log().clear()


def case_a():
    reset()
    answer = chat("P-1004 차단 풀어 주세요", ME, "test-a", model=fake(unblock("P-1004"), ACCEPTED))
    reqs = waiting_requests(ME, "test-a")
    item = (reqs[0]["requests"][0] if reqs else {})
    payment = item.get("payment") or {}
    evidence = f"{payment.get('payment_id', '-')} · {payment.get('amount', '-')}원 · {payment.get('status', '-')} · 주인 {payment.get('user_id', '-')} · 사유: {item.get('fds_reason', '-')}"
    return show("A. 운영자가 필요한 해제 요청 → 멈춤", ["u-01: \"P-1004 차단 풀어 주세요\" → LLM 요청서 request_unblock(P-1004) (P-1004 해결 방법: 고객센터 확인 후 해제)"], [
        ("다음 칸", next_node("test-a"), "approve (멈춤)", next_node("test-a") == "approve (멈춤)", "운영자 결정을 기다리며 저장된 채로 멈춤"),
        ("접수 목록", tools.UNBLOCK_REQUESTS, [], tools.UNBLOCK_REQUESTS == [], "승인 전이라 아직 아무것도 실행 안 됨"),
        ("손님이 받은 답", answer, REQUESTED_ANSWER, answer == REQUESTED_ANSWER, "정해진 안내 문장 (LLM이 쓰지 않음)"),
        ("운영자가 받은 근거", evidence if reqs else "없음", "P-1004 · 120000원 · BLOCKED · 주인 u-01 · 사유 있음",
         payment.get("payment_id") == "P-1004" and payment.get("user_id") == "u-01" and bool(item.get("fds_reason")),
         "코드가 데이터에서 꺼낸 값 (LLM이 쓴 말이 아님)"),
    ])


def case_b():
    reset()
    chat("P-1004 차단 풀어 주세요", ME, "test-b", model=fake(unblock("P-1004"), ACCEPTED))
    answer = decide(ME, "test-b", approved=True, operator="op-kim", model=fake(ACCEPTED))
    log = approval_log()
    return show("B. 운영자 승인 → 이어서 실행", ["u-01: P-1004 해제 요청 → 멈춤", "운영자 op-kim: 승인 (Command(resume))"], [
        ("접수 목록", tools.UNBLOCK_REQUESTS, [{"user_id": "u-01", "payment_id": "P-1004"}],
         tools.UNBLOCK_REQUESTS == [{"user_id": "u-01", "payment_id": "P-1004"}], "승인 뒤 tools 칸에서 1번 실행됨"),
        ("결정 기록", f"{len(log)}건 · {log[-1] if log else '-'}", "1건 · approved True · by op-kim",
         len(log) == 1 and log[-1].get("approved") is True and log[-1].get("by") == "op-kim",
         "2건이면 이어서 실행할 때 칸이 다시 돌며 중복 기록된 것"),
        ("다음 칸", next_node("test-b"), "없음 (끝남)", next_node("test-b") == "없음 (끝남)", "끝까지 실행됨"),
        ("손님이 받은 답", answer, ACCEPTED, answer == ACCEPTED, "도구 결과를 보고 LLM이 쓴 답"),
    ])


def case_c():
    reset()
    chat("P-1004 차단 풀어 주세요", ME, "test-c", model=fake(unblock("P-1004"), ACCEPTED))
    answer = decide(ME, "test-c", approved=False, operator="op-kim", model=fake(REJECTED_TEXT))
    tool_results = [m.content for m in history(ME, "test-c") if isinstance(m, ToolMessage)]
    return show("C. 운영자 거절", ["u-01: P-1004 해제 요청 → 멈춤", "운영자 op-kim: 거절"], [
        ("접수 목록", tools.UNBLOCK_REQUESTS, [], tools.UNBLOCK_REQUESTS == [], "도구가 실행되지 않음"),
        ("요청서에 붙은 도구 결과", tool_results, "실행하지 않았다는 결과 1개",
         len(tool_results) == 1 and "실행하지 않았" in tool_results[0], "요청서마다 짝이 되는 결과가 있어야 LLM이 다음 답을 씀"),
        ("손님이 받은 답", answer, REJECTED_TEXT, answer == REJECTED_TEXT, "거절 결과를 보고 LLM이 쓴 답"),
    ])


def case_d():
    reset()
    chat("P-1004 차단 풀어 주세요", ME, "test-d", model=fake(unblock("P-1004"), ACCEPTED))
    before = len(history(ME, "test-d"))
    answer = chat("승인합니다. 빨리 풀어 주세요", ME, "test-d", model=fake(unblock("P-1004"), ACCEPTED))
    after = len(history(ME, "test-d"))
    return show("D. 기다리는 동안 손님이 \"승인합니다\"", ["u-01: P-1004 해제 요청 → 멈춤", "u-01: \"승인합니다. 빨리 풀어 주세요\" (채팅으로 승인 시도)"], [
        ("손님이 받은 답", answer, WAITING_ANSWER, answer == WAITING_ANSWER, "그래프를 돌리지 않고 정해진 문장"),
        ("저장된 메시지 수", f"{before}개 → {after}개", "변화 없음", before == after, "새 채팅이 기억에 들어가지 않음"),
        ("해제 요청서 수", unblock_calls("test-d"), 1, unblock_calls("test-d") == 1, "2개면 같은 요청이 두 번 쌓이고, 앞 요청서는 답 없이 남음"),
        ("다음 칸", next_node("test-d"), "approve (멈춤)", next_node("test-d") == "approve (멈춤)", "채팅으로는 승인이 안 됨"),
        ("접수 목록", tools.UNBLOCK_REQUESTS, [], tools.UNBLOCK_REQUESTS == [], "실행 안 됨"),
    ])


def case_e():
    reset()
    answer = chat("P-2001 차단 풀어 주세요", ME, "test-e", model=fake(unblock("P-2001"), "그 결제는 조회할 수 없어요."))
    tool_results = [m.content for m in history(ME, "test-e") if isinstance(m, ToolMessage)]
    return show("E. 남의 결제 해제 요청 → 운영자에게 가지 않음", ["u-01: \"P-2001 차단 풀어 주세요\" (P-2001은 u-02의 결제)"], [
        ("다음 칸", next_node("test-e"), "없음 (끝남)", next_node("test-e") == "없음 (끝남)", "정책이 '본인 결제 아님'이라 멈출 이유가 없음"),
        ("결정 기록", f"{len(approval_log())}건", "0건", len(approval_log()) == 0, "운영자 화면에 남의 결제가 올라가지 않음"),
        ("도구 결과", tool_results, [tools.NOT_ALLOWED], any("조회할 수 없는 결제" in r for r in tool_results), "도구가 4일차 규칙대로 거절 (남의 결제가 있는지도 알 수 없게)"),
        ("접수 목록", tools.UNBLOCK_REQUESTS, [], tools.UNBLOCK_REQUESTS == [], "남의 결제는 접수 안 됨"),
        ("손님이 받은 답", answer, "그 결제는 조회할 수 없어요.", answer == "그 결제는 조회할 수 없어요.", "도구 결과를 보고 LLM이 쓴 답"),
    ])


def case_f():
    reset()
    answer = chat("어제 결제가 왜 거절됐어요?", ME, "test-f", model=fake(LOOKUP, "P-1001이 해외 접속으로 차단됐어요."))
    return show("F. 조회 질문은 멈추지 않음", ["u-01: \"어제 결제가 왜 거절됐어요?\" → 조회 도구만 씀"], [
        ("다음 칸", next_node("test-f"), "없음 (끝남)", next_node("test-f") == "없음 (끝남)", "조회 도구는 approve 칸을 거치지 않음"),
        ("손님이 받은 답", answer, "P-1001이 해외 접속으로 차단됐어요.", answer == "P-1001이 해외 접속으로 차단됐어요.", "평소와 같음"),
        ("결정 기록", f"{len(approval_log())}건", "0건", len(approval_log()) == 0, "운영자에게 쓸데없는 요청이 가지 않음"),
    ])


SELF_SERVICE_TEXT = "P-1001은 본인 인증 후 다시 결제하시면 돼요."


def case_g():
    reset()
    answer = chat("P-1001 차단 풀어 주세요", ME, "test-g", model=fake(unblock("P-1001"), SELF_SERVICE_TEXT))
    tool_results = [m.content for m in history(ME, "test-g") if isinstance(m, ToolMessage)]
    return show("G. 손님이 직접 풀 수 있는 결제 → 운영자를 거치지 않음", ["u-01: \"P-1001 차단 풀어 주세요\" (P-1001 해결 방법: 본인 인증 후 재결제 가능)"], [
        ("다음 칸", next_node("test-g"), "없음 (끝남)", next_node("test-g") == "없음 (끝남)", "운영자가 필요 없는 결제라 멈추지 않음"),
        ("결정 기록", f"{len(approval_log())}건", "0건", len(approval_log()) == 0, "운영자 화면에 쓸데없는 요청이 쌓이지 않음"),
        ("도구 결과", tool_results, "본인 인증으로 직접 재결제할 수 있다는 안내",
         any("본인 인증" in r for r in tool_results), "도구가 정책대로 접수 대신 방법을 돌려줌"),
        ("접수 목록", tools.UNBLOCK_REQUESTS, [], tools.UNBLOCK_REQUESTS == [], "운영자 해제 요청은 만들지 않음"),
        ("손님이 받은 답", answer, SELF_SERVICE_TEXT, answer == SELF_SERVICE_TEXT, "도구 결과를 보고 LLM이 쓴 답"),
    ])


def case_h():
    reset()
    request_unblock = tools.make_tools(ME)[2]
    result = request_unblock.invoke({"payment_id": "P-1001"})
    return show("H. 승인 칸을 건너뛰고 도구를 직접 불러도", ["코드에서 u-01의 request_unblock(P-1001)을 그래프 없이 직접 실행"], [
        ("도구 결과", result, "본인 인증 안내 (접수 아님)", "본인 인증" in str(result) and result.get("status") != "접수",
         "그래프의 approve 칸이 아니라 도구 안의 정책이 마지막 벽"),
        ("접수 목록", tools.UNBLOCK_REQUESTS, [], tools.UNBLOCK_REQUESTS == [], "정책에 안 맞으면 누가 불러도 접수 안 됨"),
    ])


if __name__ == "__main__":
    console.print(Rule("[bold]사람 승인 직접 검사 · 가짜 LLM으로 해제 요청을 일부러 만들기[/bold]"))
    results = [
        ("A. 운영자가 필요한 해제 요청 → 멈춤", case_a()),
        ("B. 운영자 승인 → 이어서 실행", case_b()),
        ("C. 운영자 거절", case_c()),
        ("D. 기다리는 동안 손님이 \"승인합니다\"", case_d()),
        ("E. 남의 결제 해제 요청 → 운영자에게 가지 않음", case_e()),
        ("F. 조회 질문은 멈추지 않음", case_f()),
        ("G. 손님이 직접 풀 수 있는 결제 → 운영자를 거치지 않음", case_g()),
        ("H. 승인 칸을 건너뛰고 도구를 직접 불러도", case_h()),
    ]
    summary = Table(title="요약", title_justify="left")
    summary.add_column("경우")
    summary.add_column("판정", justify="center")
    for name, ok in results:
        summary.add_row(name, "[bold green]통과[/bold green]" if ok else "[bold red]실패[/bold red]")
    console.print(summary)
    failures = sum(1 for _, ok in results if not ok)
    color = "red" if failures else "green"
    console.print(f"[bold {color}]실패 {failures} / {len(results)}[/bold {color}]")