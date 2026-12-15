from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from rich.console import Console, Group
from rich.json import JSON
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from step2_loop import MAX_STEPS, SYSTEM_PROMPT, TOOLS_BY_NAME, llm_with_tools, tools

console = Console()


def code(line, text, note):
    console.print(f"  [dim]{line:>3}행 │[/dim] [cyan]{escape(text)}[/cyan]  [yellow]{escape(note)}[/yellow]")


def who_wrote(m):
    if isinstance(m, SystemMessage):
        return "내 코드 (규칙)"
    if isinstance(m, HumanMessage):
        return "손님"
    if isinstance(m, ToolMessage):
        return "내 코드 (도구 결과)"
    return "LLM"


def summary(m):
    calls = getattr(m, "tool_calls", None)
    if calls:
        return "요청서: " + ", ".join(f"{c['name']}({c['args']})" for c in calls)
    text = str(m.content).replace("\n", " ").strip()
    return text if len(text) <= 50 else text[:50] + "…"


def show_messages(messages, new_from):
    table = Table(title=f"messages (총 {len(messages)}개, 초록색 = 이번 바퀴에 추가)")
    table.add_column("#", justify="right")
    table.add_column("종류")
    table.add_column("쓴 쪽")
    table.add_column("내용")
    for i, m in enumerate(messages, start=1):
        style = "bold green" if i > new_from else ""
        table.add_row(str(i), type(m).__name__, who_wrote(m), escape(summary(m)), style=style)
    console.print(table)


def show_reply(reply):
    calls = [
        {"name": c["name"], "args": c["args"], "id": str(c.get("id"))[:8] + "…"}
        for c in reply.tool_calls
    ]
    body = Group(
        Text("content: " + repr(reply.content)),
        Text("tool_calls:"),
        JSON.from_data(calls),
    )
    console.print(Panel(body, title="LLM 답장 (AIMessage)", border_style="magenta"))


def run_agent_traced(question):
    console.print(Rule("[bold]준비 단계 · 파일을 불러올 때 딱 1번[/bold]"))
    code(11, "tools = [get_recent_payments, get_fds_reason]", f"→ 도구 {len(tools)}개")
    code(12, "llm_with_tools = get_llm().bind_tools(tools)", "→ 도구 설명서가 붙은 LLM (아직 요청 0번)")
    code(14, "TOOLS_BY_NAME = {t.name: t for t in tools}", f"→ {list(TOOLS_BY_NAME)}")

    console.print(Rule("[bold]실행 단계 · run_agent(질문) 호출[/bold]"))
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(question)]
    code(19, "messages = [SystemMessage(...), HumanMessage(question)]", "→ 대화 기록 시작")
    show_messages(messages, 0)

    for step in range(1, MAX_STEPS + 1):
        console.print(Rule(f"[bold magenta]{step}바퀴[/bold magenta]"))
        code(22, "reply = llm_with_tools.invoke(messages)", f"← LLM 호출 (기록 {len(messages)}개 전송)")
        reply = llm_with_tools.invoke(messages)
        show_reply(reply)

        before = len(messages)
        messages.append(reply)
        code(23, "messages.append(reply)", f"→ 기록 {len(messages)}개")

        if not reply.tool_calls:
            code(25, "if not reply.tool_calls:", "→ 요청서 0개라서 최종 답변")
            code(27, "return reply.content", "→ 함수 종료")
            show_messages(messages, before)
            console.print(Panel(escape(reply.content), title="손님이 보는 최종 답변", border_style="green"))
            return reply.content

        code(25, "if not reply.tool_calls:", f"→ 요청서 {len(reply.tool_calls)}개라서 계속 진행")
        for call in reply.tool_calls:
            code(29, "for call in reply.tool_calls:", f"→ 이번 요청서: {call['name']}")
            if call["name"] not in TOOLS_BY_NAME:
                result = f"{call['name']}라는 도구는 없습니다."
                code(33, "result = '...라는 도구는 없습니다.'", "→ 없는 도구를 요청함")
            else:
                result = TOOLS_BY_NAME[call["name"]].invoke(call["args"])
                code(36, 'result = tool.invoke(call["args"])', "← 내 코드가 실제로 실행")
            console.print(Panel(JSON.from_data(result), title=f"도구 실행 결과 ({call['name']})", border_style="cyan"))
            messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))
            code(39, "messages.append(ToolMessage(...))", f"→ 기록 {len(messages)}개")
        show_messages(messages, before)

    code(41, 'return "반복 상한에 도달해..."', "→ 5바퀴를 다 씀")
    return "반복 상한에 도달해 답변을 끝내지 못했어요."


if __name__ == "__main__":
    run_agent_traced("어제 결제가 왜 거절됐어요?")