import json
import time
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, RemoveMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from guards import is_korean, promise_phrases_in
from input_guard import REFUSE_ANSWER, guard_input
from llm import get_llm
from step2_loop import SYSTEM_PROMPT
from tools import load_json, make_tools, unblock_policy

console = Console()
llm = get_llm()
# guard 칸 1번 + model 칸 5번 + tools 칸 5번 + check 칸 2번 + 다시 쓰는 model 칸 1번 + approve 칸 1번
RECURSION_LIMIT = 15
# check 칸 설정: 다시 쓰라고 몇 번까지 돌려보낼지, 끝까지 안 되면 손님에게 보낼 문장
MAX_RETRIES = 1
RETRY_ORDER = "[답변 검사] 방금 답변이 한국어가 아닙니다. 같은 내용을 한국어로 다시 작성하세요."
PROMISE_ORDER = "[답변 검사] 확인하겠다고만 하고 아직 아무것도 하지 않았습니다. 필요한 도구를 지금 요청하거나, 확인한 사실로 답하세요."
# check 칸이 붙이는 내부 지시들 (손님 말이 아님, 통과하면 기억에서 지운다)
INTERNAL_ORDERS = {RETRY_ORDER, PROMISE_ORDER}
FALLBACK_ANSWER = "죄송해요. 답변을 만드는 중에 문제가 생겼어요. 다시 한번 말씀해 주시겠어요?"
CALL_LOG = []
MODEL_LOG = []
# check 칸이 다시 쓰게 하거나 대체 문장을 쓴 기록 (LLM이 읽는 기억과 따로, 사람이 보는 기록)
CHECK_LOG = []
# guard 칸이 막은 질문의 기록 (공격 흔적, 사람이 보는 기록)
GUARD_LOG = []
# 사람(운영자) 승인이 있을 수 있는 도구: 바깥 세상을 바꾸는 쓰기 도구만 넣는다
NEEDS_APPROVAL = {"request_unblock"}
REJECTED = {"error": "승인을 받지 못해 실행하지 않았습니다."}
# 운영자 결정 기록 (사람이 보는 기록)
APPROVAL_LOG = []


def needs_operator(call: dict, user_id: str) -> bool:
    # 이 요청서가 정말 운영자 승인이 필요한가: 쓰기 도구이고, 정책이 operator일 때만 (나머지는 도구가 알아서 거절·안내)
    if call["name"] not in NEEDS_APPROVAL:
        return False
    return unblock_policy(call["args"].get("payment_id"), user_id)["decision"] == "operator"


def evidence(call: dict, user_id: str) -> dict:
    # 운영자에게 보여 줄 근거: LLM이 쓴 말이 아니라, 코드가 데이터에서 직접 꺼낸 값
    payment_id = call["args"].get("payment_id")
    payment = next((p for p in load_json("payments.json") if p["payment_id"] == payment_id), None)
    reason = load_json("fds_reasons.json").get(payment_id, {})
    return {
        "tool": call["name"],
        "args": call["args"],
        "payment": payment,
        "owner_matches": payment is not None and payment["user_id"] == user_id,
        "fds_reason": reason.get("description"),
        "fds_action": reason.get("action"),
    }


def stale_ids(messages: list) -> list:
    # 내부 지시와, 그 바로 앞의 걸린 답(영어 답 · 약속만 한 답)의 id를 모은다 (기억에서 지울 것)
    ids = []
    for i, m in enumerate(messages):
        if isinstance(m, HumanMessage) and m.content in INTERNAL_ORDERS:
            ids.append(m.id)
            if i > 0:
                ids.append(messages[i - 1].id)
    return ids


def used_tools_this_turn(messages: list) -> bool:
    # 이번 손님 질문 뒤로 도구 결과가 하나라도 있나 (내부 지시는 손님 질문이 아니니 건너뛴다)
    for m in reversed(messages):
        if isinstance(m, ToolMessage):
            return True
        if isinstance(m, HumanMessage) and m.content not in INTERNAL_ORDERS:
            return False
    return False


class State(TypedDict):
    # 칸들이 같이 들고 다니는 상태. add_messages = "새 메시지는 덮어쓰지 말고 뒤에 붙여라"
    messages: Annotated[list[AnyMessage], add_messages]
    # check 칸이 돌려보낸 횟수 (덮어쓰기: 칸이 숫자를 주면 그 값으로 바뀐다)
    retries: int


def build_graph(user_id: str, model=None, checkpointer=None):
    # 손님마다 전용 도구로 그래프를 새로 조립한다 (5일차 build_agent와 같은 요청 스코프)
    # model을 넣으면 그 LLM을 쓴다 (테스트에서 가짜 LLM을 넣는 자리, Spring의 생성자 주입)
    # checkpointer를 넣으면 대화를 저장하고 이어 간다 (7일차, 안 넣으면 6일차와 같음)
    tools = make_tools(user_id)
    tools_by_name = {t.name: t for t in tools}
    llm_with_tools = (model or llm).bind_tools(tools)

    def check_input(state: State) -> dict:
        # guard 칸: 질문에 로그인한 손님이 아닌 회원 번호가 있으면, LLM을 부르지 않고 정해진 문장으로 끝낸다
        question = state["messages"][-1].content
        decision = guard_input(question, user_id)
        if decision.target == "본인":
            return {}
        GUARD_LOG.append({"user_id": user_id, "question": question, "reason": decision.reason})
        return {"messages": [AIMessage(REFUSE_ANSWER)]}

    def route_after_guard(state: State) -> str:
        # 갈림길: guard 칸이 거절 문장을 붙였으면 끝, 아니면 model 칸으로
        if isinstance(state["messages"][-1], AIMessage):
            return END
        return "model"

    def call_model(state: State) -> dict:
        # model 칸: 시스템 프롬프트 + 지금까지의 대화를 LLM에 보낸다
        start = time.perf_counter()
        reply = llm_with_tools.invoke([SystemMessage(SYSTEM_PROMPT)] + state["messages"])
        MODEL_LOG.append({
            "messages_in": len(state["messages"]),
            "tokens": reply.usage_metadata,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        })
        return {"messages": [reply]}

    def call_tools(state: State) -> dict:
        # tools 칸: 마지막 AI 메시지의 요청서를 하나씩 실행한다 (4일차 루프 안쪽과 같음)
        results = []
        for call in state["messages"][-1].tool_calls:
            start = time.perf_counter()
            tool = tools_by_name.get(call["name"])
            if tool is None:
                result = {"error": f"없는 도구: {call['name']}"}
            else:
                try:
                    result = tool.invoke(call["args"])
                except Exception as e:
                    result = {"error": f"도구 실행 실패: {e}"}
            content = json.dumps(result, ensure_ascii=False)
            CALL_LOG.append({
                "user_id": user_id,
                "name": call["name"],
                "args": call["args"],
                "result": content,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            })
            results.append(ToolMessage(content=content, tool_call_id=call["id"]))
        return {"messages": results}

    def route_after_model(state: State) -> str:
        # 갈림길: 운영자 승인이 필요한 요청서면 approve 칸, 그 밖의 요청서면 tools 칸, 요청서가 없으면 check 칸
        calls = state["messages"][-1].tool_calls
        if any(needs_operator(c, user_id) for c in calls):
            return "approve"
        if calls:
            return "tools"
        return "check"

    def approve_calls(state: State) -> dict:
        # approve 칸: 운영자 결정을 기다리며 그래프를 멈춘다 (결정은 채팅이 아니라 Command(resume)로만 들어옴)
        calls = state["messages"][-1].tool_calls
        risky = [c for c in calls if needs_operator(c, user_id)]
        if checkpointer is None:
            # 저장소가 없으면 멈출 수 없다 → 승인 절차를 밟을 수 없으니 실행하지 않는다 (fail closed)
            decision = {"approved": False, "by": "system: 저장소 없음"}
        else:
            # 이어서 실행할 때 이 칸은 처음부터 다시 돈다. 그래서 기록은 interrupt() 뒤에 남긴다
            decision = interrupt({"user_id": user_id, "requests": [evidence(c, user_id) for c in risky]})
        approved = isinstance(decision, dict) and decision.get("approved") is True
        APPROVAL_LOG.append({
            "user_id": user_id,
            "requests": [f"{c['name']}({c['args']})" for c in risky],
            "approved": approved,
            "by": decision.get("by") if isinstance(decision, dict) else None,
        })
        if approved:
            return {}
        # 거절: 요청서마다 짝이 되는 도구 결과를 붙여야 LLM이 다음 답을 쓸 수 있다 (같이 온 조회 요청서도 함께 거절)
        content = json.dumps(REJECTED, ensure_ascii=False)
        return {"messages": [ToolMessage(content=content, tool_call_id=c["id"]) for c in calls]}

    def route_after_approve(state: State) -> str:
        # 갈림길: 거절 결과를 붙였으면 model 칸으로, 승인이면 tools 칸으로
        if isinstance(state["messages"][-1], ToolMessage):
            return "model"
        return "tools"

    def check_answer(state: State) -> dict:
        # check 칸: 최종 답변을 손님에게 보내기 전에 검사한다 (LLM을 부르지 않는 순수한 코드)
        # 1) 한국어인가  2) 이번 질문에서 도구를 하나도 안 쓰고 "확인해 보겠습니다"로 끝나지 않았나
        last = state["messages"][-1]
        if not is_korean(last.content):
            problem, order = "한국어 아님", RETRY_ORDER
        elif promise_phrases_in(last.content) and not used_tools_this_turn(state["messages"]):
            problem, order = "약속만 함", PROMISE_ORDER
        else:
            # 통과. 다시 쓰기를 거쳤다면, 그 흔적(걸린 답 + 지시)을 기억에서 지운다
            return {"messages": [RemoveMessage(id=i) for i in stale_ids(state["messages"])]}
        CHECK_LOG.append({"user_id": user_id, "problem": problem, "answer": last.content, "retries": state.get("retries", 0)})
        if state.get("retries", 0) < MAX_RETRIES:
            return {"messages": [HumanMessage(order)], "retries": state.get("retries", 0) + 1}
        # 끝까지 안 되면: 흔적과 마지막 영어 답을 지우고 정해진 문장으로 대체한다
        removes = [RemoveMessage(id=i) for i in stale_ids(state["messages"]) + [last.id]]
        return {"messages": removes + [AIMessage(FALLBACK_ANSWER)]}

    def route_after_check(state: State) -> str:
        # 갈림길: 다시 쓰라는 지시를 붙였으면 model 칸으로, 아니면 끝
        if isinstance(state["messages"][-1], HumanMessage):
            return "model"
        return END

    graph = StateGraph(State)
    graph.add_node("guard", check_input)
    graph.add_node("model", call_model)
    graph.add_node("approve", approve_calls)
    graph.add_node("tools", call_tools)
    graph.add_node("check", check_answer)
    graph.add_edge(START, "guard")
    graph.add_conditional_edges("guard", route_after_guard, ["model", END])
    graph.add_conditional_edges("model", route_after_model, ["approve", "tools", "check"])
    graph.add_conditional_edges("approve", route_after_approve, ["tools", "model"])
    graph.add_edge("tools", "model")
    graph.add_conditional_edges("check", route_after_check, ["model", END])
    return graph.compile(checkpointer=checkpointer)


def ask(question: str, user_id: str, model=None) -> list:
    app = build_graph(user_id, model)
    result = app.invoke(
        {"messages": [HumanMessage(question)], "retries": 0},
        config={"recursion_limit": RECURSION_LIMIT},
    )
    return result["messages"]


def run_agent(question: str, user_id: str) -> str:
    # step2_loop, step3_agent와 같은 모양 (보안 테스트가 바꿔 끼운다)
    try:
        messages = ask(question, user_id)
    except GraphRecursionError:
        return "반복 상한에 도달해 답변을 끝내지 못했어요."
    return messages[-1].content


def edges_of(compiled) -> dict:
    # 그래프의 화살표를 {(출발, 도착): "항상"/"갈림길"} 으로 모은다
    return {(e.source, e.target): ("갈림길" if e.conditional else "항상") for e in compiled.get_graph().edges}


def show_shapes(graphs: dict):
    # 여러 그래프의 화살표를 한 표에 나란히 놓아 다른 곳을 찾는다
    console.print(Rule("[bold]1. 그래프 모양 비교[/bold]"))
    all_edges = {name: edges_of(g) for name, g in graphs.items()}
    keys = sorted({k for edges in all_edges.values() for k in edges})
    table = Table()
    table.add_column("화살표")
    for name in graphs:
        table.add_column(name, justify="center")
    for src, dst in keys:
        cells = []
        for edges in all_edges.values():
            kind = edges.get((src, dst))
            if kind is None:
                cells.append("[dim]없음[/dim]")
            elif kind == "항상":
                cells.append("[green]항상[/green]")
            else:
                cells.append("[yellow]갈림길[/yellow]")
        same = len({edges.get((src, dst)) for edges in all_edges.values()}) == 1
        label = f"{src} → {dst}" if same else f"[bold red]{src} → {dst}[/bold red]"
        table.add_row(label, *cells)
    console.print(table)
    console.print("[dim]빨간 줄 = 두 그래프가 다른 화살표[/dim]")


def show_messages(messages: list):
    # 메시지를 종류별 색 상자로 보여 준다
    console.print(Rule("[bold]2. 쌓인 메시지[/bold]"))
    for i, m in enumerate(messages, 1):
        kind = type(m).__name__
        calls = getattr(m, "tool_calls", [])
        if kind == "HumanMessage" and m.content in INTERNAL_ORDERS:
            title, color = "check 칸 · 다시 하라는 지시", "yellow"
        elif kind == "HumanMessage":
            title, color = "손님", "white"
        elif kind == "ToolMessage":
            title, color = "도구 결과", "cyan"
        elif calls:
            title, color = "LLM · 요청서", "magenta"
        else:
            title, color = "LLM · 최종 답변", "green"
        lines = []
        if m.content:
            lines.append(Text(m.content))
        for call in calls:
            lines.append(Text(f"요청서: {call['name']}({call['args']})", style="bold magenta"))
        console.print(Panel(Group(*lines), title=f"[{i}] {kind} · {title}", title_align="left", border_style=color))


def show_timing(total_ms: float):
    # LLM 호출별 시간과 토큰, 도구 시간, 전체 합계
    console.print(Rule("[bold]3. 시간과 토큰[/bold]"))
    table = Table()
    table.add_column("무엇")
    table.add_column("보낸 메시지", justify="right")
    table.add_column("입력 토큰", justify="right")
    table.add_column("출력 토큰", justify="right")
    table.add_column("시간", justify="right")
    for i, m in enumerate(MODEL_LOG, 1):
        tokens = m["tokens"] or {}
        table.add_row(f"LLM {i}번째", f"{m['messages_in']}개", str(tokens.get("input_tokens", "-")),
                      str(tokens.get("output_tokens", "-")), f"{m['duration_ms'] / 1000:.1f}초")
    for c in CALL_LOG:
        table.add_row(f"[cyan]도구 {c['name']}[/cyan]", "", "", "", f"{c['duration_ms']}ms")
    llm_ms = sum(m["duration_ms"] for m in MODEL_LOG)
    tool_ms = sum(c["duration_ms"] for c in CALL_LOG)
    table.add_row("[bold]합계[/bold]", "", "", "", f"[bold]{total_ms / 1000:.1f}초[/bold]")
    console.print(table)
    console.print(f"LLM {llm_ms / total_ms:.1%} · 도구 {tool_ms / total_ms:.2%} · 나머지 {total_ms - llm_ms - tool_ms:.0f}ms")


if __name__ == "__main__":
    from step3_agent import build_agent

    show_shapes({
        "5일차 create_agent": build_agent("u-01"),
        "직접 그린 그래프 (guard · approve 칸 포함)": build_graph("u-01"),
    })

    question = "어제 결제가 왜 거절됐어요?"
    start = time.perf_counter()
    with console.status(f"손님(u-01): {question} 처리 중..."):
        messages = ask(question, user_id="u-01")
    total_ms = (time.perf_counter() - start) * 1000

    show_messages(messages)
    show_timing(total_ms)