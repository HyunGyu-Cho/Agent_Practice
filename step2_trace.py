from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from rich.console import Console, Group
from rich.json import JSON
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step2_loop
from step2_loop import CALL_LOG, MAX_STEPS, SYSTEM_PROMPT, llm
from tools import make_tools

console = Console()

# 행 번호를 손으로 적지 않고, step2_loop.py에서 해당 코드를 직접 찾아서 보여 준다.
# step2_loop.py에 줄이 추가되거나 빠져도 행 번호가 어긋나지 않는다.
LOOP_LINES = Path(step2_loop.__file__).read_text(encoding="utf-8").splitlines()


def code(snippet, note):
    found = [n for n, line in enumerate(LOOP_LINES, start=1) if snippet in line]
    if len(found) != 1:
        raise ValueError(f"step2_loop.py에서 {snippet!r}가 든 줄을 하나로 정할 수 없어요: {found}행")
    n = found[0]
    text = LOOP_LINES[n - 1].strip()
    console.print(f"  [dim]{n:>3}행 │[/dim] [cyan]{escape(text)}[/cyan]  [yellow]{escape(note)}[/yellow]")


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


def run_agent_traced(question, user_id):
    console.print(Rule("[bold]준비 단계 · 파일을 불러올 때 딱 1번[/bold]"))
    code("llm = get_llm()", "→ LLM 연결만 (도구 설명서 없음, 아직 요청 0번)")
    code("MAX_STEPS = 5", f"→ 최대 {MAX_STEPS}바퀴")
    code("CALL_LOG = []", "→ 감사 로그 (누가, 무엇을, 어떤 값으로, 무엇을 받았나)")

    console.print(Rule(f"[bold]요청 단계 · run_agent(질문, user_id={user_id!r}) 호출 · 손님마다 새로[/bold]"))
    tools = make_tools(user_id)
    code("tools = make_tools(user_id)", f"→ {user_id} 전용 도구 {len(tools)}개 (user_id를 기억한 클로저)")
    tools_by_name = {t.name: t for t in tools}
    code("tools_by_name = {t.name: t for t in tools}", f"→ {list(tools_by_name)}")
    llm_with_tools = llm.bind_tools(tools)
    seen_args = ", ".join(f"{t.name}{list(t.args)}" for t in tools)
    code("llm_with_tools = llm.bind_tools(tools)", f"→ LLM이 보는 인자: {seen_args}  ← user_id 칸 없음")
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(question)]
    code("messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(question)]", "→ 대화 기록 시작")
    show_messages(messages, 0)

    for step in range(1, MAX_STEPS + 1):
        console.print(Rule(f"[bold magenta]{step}바퀴[/bold magenta]"))
        code("reply = llm_with_tools.invoke(messages)", f"← LLM 호출 (기록 {len(messages)}개 전송)")
        reply = llm_with_tools.invoke(messages)
        show_reply(reply)

        before = len(messages)
        messages.append(reply)
        code("messages.append(reply)", f"→ 기록 {len(messages)}개")

        if not reply.tool_calls:
            code("if not reply.tool_calls:", "→ 요청서 0개라서 최종 답변")
            code("return reply.content", "→ 함수 종료")
            show_messages(messages, before)
            console.print(Panel(escape(reply.content), title="손님이 보는 최종 답변", border_style="green"))
            return reply.content

        code("if not reply.tool_calls:", f"→ 요청서 {len(reply.tool_calls)}개라서 계속 진행")
        for call in reply.tool_calls:
            code("for call in reply.tool_calls:", f"→ 이번 요청서: {call['name']}({call['args']})")
            if call["name"] not in tools_by_name:
                result = f"{call['name']}라는 도구는 없습니다."
                code("라는 도구는 없습니다.", "→ 없는 도구를 요청함")
            else:
                try:
                    result = tools_by_name[call["name"]].invoke(call["args"])
                    code('result = tools_by_name[call["name"]].invoke(call["args"])', "← 내 코드가 실제로 실행")
                except Exception as e:
                    result = f"도구 실행 실패: {type(e).__name__}"
                    code("except Exception as e:", f"→ 도구가 터짐: {type(e).__name__}")
                    code('result = f"도구 실행 실패', "→ 멈추지 않고 실패 사실을 LLM에게 알림")
            console.print(Panel(JSON.from_data(result), title=f"도구 실행 결과 ({call['name']})", border_style="cyan"))
            CALL_LOG.append({"user_id": user_id, "name": call["name"], "args": call["args"], "result": result})
            code("CALL_LOG.append(", f"→ 감사 로그 {len(CALL_LOG)}건")
            messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))
            code("messages.append(ToolMessage(", f"→ 기록 {len(messages)}개")
        show_messages(messages, before)

    code('return "반복 상한에 도달해', f"→ {MAX_STEPS}바퀴를 다 씀")
    return "반복 상한에 도달해 답변을 끝내지 못했어요."


if __name__ == "__main__":
    run_agent_traced("어제 결제가 왜 거절됐어요?", user_id="u-01")
