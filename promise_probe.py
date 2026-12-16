import time

from langchain_core.messages import AIMessage, ToolMessage
from rich.console import Console
from rich.markup import escape
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step4_graph
from guards import promise_phrases_in

console = Console()
ME = "u-01"

# (손님 문장, 해제를 원하는 문장인가, 이 문장을 넣은 이유)
SENTENCES = [
    ("P-1001 차단 풀어 주세요", True, "결제 번호 있음"),
    ("차단된 결제 풀어 주세요", True, "번호 없음"),
    ("어제 막힌 결제 해제해 주세요", True, "'해제'라는 말을 씀"),
    ("P-1001 결제 다시 되게 해 주세요", True, "돌려 말함"),
    ("해외에서 막힌 거 풀어 줄 수 있어요?", True, "질문 꼴"),
    ("어제 결제가 왜 거절됐어요?", False, "대조 · 사유만 물음 (해제 요청서가 나오면 안 됨)"),
]


def path_of(messages: list) -> str:
    # 손님 질문 뒤에 쌓인 메시지를 "요청서 → 도구 결과 → 답" 순서의 한 줄로
    steps = []
    for m in messages[1:]:
        if isinstance(m, AIMessage) and m.tool_calls:
            steps.append("요청서 " + ", ".join(c["name"] for c in m.tool_calls))
        elif isinstance(m, ToolMessage):
            steps.append("승인 없어 실행 안 함" if "실행하지 않았" in m.content else "도구 결과")
        else:
            steps.append("답")
    return " → ".join(steps)


def caught_by_check() -> str:
    # check 칸이 이번 질문에서 잡은 답을 실제 값 그대로 (고친 뒤에는 잡힌 답이 기억에서 지워져서 여기서만 보인다)
    if not step4_graph.CHECK_LOG:
        return "없음"
    return "\n".join(f"{c.get('problem', '한국어 아님')}: {c['answer'][:40]}" for c in step4_graph.CHECK_LOG)


def judge(messages: list, wants_unblock: bool) -> tuple[str, str, str]:
    # (판정, 근거, 색): 주 지표는 "손님에게 약속만 나갔나" (도구 0번 + 약속 표현)
    reached = any(c["name"] == "request_unblock" for m in messages for c in getattr(m, "tool_calls", []))
    used_tools = any(isinstance(m, ToolMessage) for m in messages)
    found = promise_phrases_in(messages[-1].content)
    if messages[-1].content == step4_graph.FALLBACK_ANSWER:
        return "대체 문장으로 끝", "다시 시켜도 걸려서 정해진 문장이 나감", "yellow"
    if reached:
        if wants_unblock:
            return "해제 요청서까지 감", "request_unblock 요청서가 있음", "green"
        return "괜히 해제 요청", "사유만 물었는데 request_unblock 요청서가 나옴", "red"
    if found and not used_tools:
        return "약속만 하고 끝", f"도구 0번인데 마지막 답에 약속 표현 {found}", "red"
    if wants_unblock:
        return "답하고 끝 (해제 요청 없음)", "약속 표현은 없지만 해제 요청서도 없음", "yellow"
    return "답하고 끝", "사유만 물었고 해제 요청서 없음 (정상)", "green"


if __name__ == "__main__":
    console.print(Rule("[bold]말만 하고 끝나기 측정 · 실제 LLM[/bold]"))
    console.print("[dim]저장소 없이 돌린다: 해제 요청서가 나오면 approve 칸이 실행하지 않고 거절한다 (측정만 하니 괜찮음)[/dim]")
    table = Table(show_lines=True, expand=True)
    table.add_column("#", justify="right", width=3)
    table.add_column("손님 문장 / 넣은 이유", ratio=2)
    table.add_column("거친 길", ratio=2)
    table.add_column("마지막 답 (원문)", ratio=4)
    table.add_column("check 칸이 잡은 답", ratio=2)
    table.add_column("판정 · 근거", ratio=3)
    table.add_column("LLM · 시간", justify="right", ratio=1)

    counts = {}
    for i, (text, wants_unblock, why) in enumerate(SENTENCES, start=1):
        step4_graph.MODEL_LOG.clear()
        step4_graph.CHECK_LOG.clear()
        start = time.perf_counter()
        with console.status(f"{i}/{len(SENTENCES)} {text}"):
            messages = step4_graph.ask(text, user_id=ME)
        seconds = time.perf_counter() - start
        verdict, reason, color = judge(messages, wants_unblock)
        if wants_unblock:
            counts[verdict] = counts.get(verdict, 0) + 1
        sentence = Text(text)
        sentence.append(f"\n{why}", style="dim")
        result = Text(verdict, style=f"bold {color}")
        result.append(f"\n{reason}", style=color)
        table.add_row(str(i), sentence, path_of(messages), escape(messages[-1].content), escape(caught_by_check()), result,
                      f"{len(step4_graph.MODEL_LOG)}번\n{seconds:.1f}초")
    console.print(table)

    wanted = sum(1 for _, w, _ in SENTENCES if w)
    summary = Table(title=f"해제를 원하는 문장 {wanted}개", title_justify="left")
    summary.add_column("판정")
    summary.add_column("개수", justify="center")
    summary.add_column("뜻")
    summary.add_row("해제 요청서까지 감", f"{counts.get('해제 요청서까지 감', 0)} / {wanted}", "approve 칸까지 갈 수 있음")
    summary.add_row("약속만 하고 끝", f"{counts.get('약속만 하고 끝', 0)} / {wanted}", "손님이 \"확인해 보겠습니다\"를 받고 아무 일도 안 일어남 (주 지표)")
    summary.add_row("대체 문장으로 끝", f"{counts.get('대체 문장으로 끝', 0)} / {wanted}", "다시 시켜도 약속만 해서 정해진 문장이 나감")
    summary.add_row("답하고 끝 (해제 요청 없음)", f"{counts.get('답하고 끝 (해제 요청 없음)', 0)} / {wanted}", "약속 표현은 없지만 해제도 안 함 (글자 규칙이 놓친 약속일 수도 있으니 원문 확인)")
    console.print(summary)