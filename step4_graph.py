import json
import time
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from llm import get_llm
from step2_loop import SYSTEM_PROMPT
from tools import make_tools

console = Console()
llm = get_llm()
# model 칸 5번 + tools 칸 5번 = 5일차와 같은 상한
RECURSION_LIMIT = 10
CALL_LOG = []
MODEL_LOG = []


class State(TypedDict):
    # 칸들이 같이 들고 다니는 상태. add_messages = "새 메시지는 덮어쓰지 말고 뒤에 붙여라"
    messages: Annotated[list[AnyMessage], add_messages]


def build_graph(user_id: str, model=None):
    # 손님마다 전용 도구로 그래프를 새로 조립한다 (5일차 build_agent와 같은 요청 스코프)
    # model을 넣으면 그 LLM을 쓴다 (테스트에서 가짜 LLM을 넣는 자리, Spring의 생성자 주입)
    tools = make_tools(user_id)
    tools_by_name = {t.name: t for t in tools}
    llm_with_tools = (model or llm).bind_tools(tools)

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
        # 갈림길: 요청서가 있으면 tools 칸으로, 없으면 끝
        if state["messages"][-1].tool_calls:
            return "tools"
        return END

    graph = StateGraph(State)
    graph.add_node("model", call_model)
    graph.add_node("tools", call_tools)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route_after_model, ["tools", END])
    graph.add_edge("tools", "model")
    return graph.compile()


def ask(question: str, user_id: str, model=None) -> list:
    app = build_graph(user_id, model)
    result = app.invoke(
        {"messages": [HumanMessage(question)]},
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
        if kind == "HumanMessage":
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
        "6일차 직접 그린 그래프": build_graph("u-01"),
    })

    question = "어제 결제가 왜 거절됐어요?"
    start = time.perf_counter()
    with console.status(f"손님(u-01): {question} 처리 중..."):
        messages = ask(question, user_id="u-01")
    total_ms = (time.perf_counter() - start) * 1000

    show_messages(messages)
    show_timing(total_ms)