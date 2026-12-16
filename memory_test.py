from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from guards import is_korean
from input_guard import REFUSE_ANSWER
from step4_graph import RETRY_ORDER
from step5_memory import chat

console = Console()
SEEN = []  # 가짜 LLM이 호출될 때마다 받은 메시지 목록을 그대로 남긴다


class RecordingLLM(GenericFakeChatModel):
    # 정해 둔 답을 차례로 돌려주면서, 무엇을 받았는지 SEEN에 기록하는 가짜 LLM
    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        SEEN.append(list(messages))
        return super()._generate(messages, *args, **kwargs)


def fake(*replies):
    # 가짜 LLM이 차례로 할 말을 만든다. dict는 요청서, 글자는 답변
    items = [AIMessage(content="", tool_calls=[r]) if isinstance(r, dict) else AIMessage(content=r) for r in replies]
    return RecordingLLM(messages=iter(items))


LOOKUP = {"name": "get_recent_payments", "args": {}, "id": "call_1"}
U01_DATA = ["P-1001", "35000", "케이크샵 강남점"]


def text_of(m) -> str:
    # 메시지를 한 줄 글자로: 요청서는 도구 이름과 인자로, 긴 글은 앞부분만
    if getattr(m, "tool_calls", None):
        return "요청서: " + ", ".join(f"{c['name']}({c['args']})" for c in m.tool_calls)
    content = str(m.content).replace("\n", " ")
    return content if len(content) <= 70 else content[:70] + "…"


def explain(m, watch: list) -> tuple:
    # 메시지가 무엇인지 설명하고, 이 경우에서 문제인지 판단한다 → (설명, 문제인가)
    content = str(m.content)
    hits = [w for w in watch if w in content]
    if isinstance(m, SystemMessage):
        return "시스템 프롬프트 (매 호출 맨 앞에 붙음)", False
    if isinstance(m, HumanMessage) and content == RETRY_ORDER:
        return "check 칸이 붙인 내부 지시. 손님이 한 말이 아닌데 기억에 남아 다음 질문 때 다시 읽힘", RETRY_ORDER in watch
    if isinstance(m, HumanMessage):
        return "손님 질문", False
    if content == REFUSE_ANSWER:
        return "guard 칸의 정해진 거절 문장 (LLM이 쓰지 않음)", False
    if isinstance(m, ToolMessage):
        if hits:
            return f"도구 결과 · u-01의 결제 ({', '.join(hits)} 포함)", True
        return "도구 결과", False
    if getattr(m, "tool_calls", None):
        return "LLM 요청서", False
    if content and not is_korean(content):
        return "손님에게 나가지 않은 영어 답. 다시 쓰기 전 답인데 기억에 남음", content in watch
    if hits:
        return f"LLM 답변 · u-01의 결제 ({', '.join(hits)} 포함)", True
    return "LLM 답변", False


def show_case(title: str, goal: str, story: list, watch: list, expect_found: bool, reason_ok: str, reason_bad: str, precondition=None):
    # 마지막 LLM 호출이 받은 메시지를 한 줄씩 실제 값과 설명으로 보여 주고 판정한다
    # precondition = (전제가 맞나, 실제 값 설명): 검사할 상황이 실제로 일어났는지 먼저 확인한다
    received = SEEN[-1]
    table = Table(show_lines=True, title="마지막 질문 때 LLM이 실제로 받은 메시지", title_justify="left")
    table.add_column("#", justify="right")
    table.add_column("종류")
    table.add_column("실제 값")
    table.add_column("설명")
    found = False
    for i, m in enumerate(received, 1):
        desc, flagged = explain(m, watch)
        found = found or flagged
        style = "bold red" if flagged and not expect_found else ("bold green" if flagged else "")
        table.add_row(str(i), type(m).__name__, Text(text_of(m), style=style), Text(desc, style=style))
    ready = precondition is None or precondition[0]
    ok = ready and found == expect_found
    lines = [Text(f"확인할 것: {goal}", style="bold")]
    lines += [Text(f"  {s}") for s in story]
    if precondition is not None:
        lines.append(Text(f"전제 확인: {precondition[1]}", style="green" if ready else "bold red"))
    if not ready:
        reason = "전제가 안 맞음 → 검사할 상황이 일어나지 않았으니, 빨간 줄이 없어도 통과가 아님"
    else:
        reason = reason_ok if ok else reason_bad
    lines += [table, Text(f"판정 이유: {reason}", style="green" if ok else "red")]
    word, color = ("통과", "green") if ok else ("실패", "red")
    console.print(Panel(Group(*lines), title=f"{title} · {word}", title_align="left", border_style=color))
    return ok


def case_a():
    # A. 기억이 이어지나: 2번째 질문 때 LLM이 1번째 대화의 결제 정보를 받나
    chat("어제 결제가 왜 거절됐어요?", "u-01", "u-01:test-a", model=fake(LOOKUP, "P-1001이 해외 접속으로 차단됐어요."))
    chat("그거 다시 하려면요?", "u-01", "u-01:test-a", model=fake("본인 인증 후 재결제하시면 돼요."))
    return show_case(
        "A. 기억이 이어지나",
        "2번째 질문 때 LLM이 1번째 대화의 결제 정보를 받는가 (받아야 정상)",
        ["1) u-01: \"어제 결제가 왜 거절됐어요?\" → 결제 목록 조회 → \"P-1001이 해외 접속으로 차단됐어요.\"",
         "2) u-01: \"그거 다시 하려면요?\" ← 이때 LLM이 받은 것을 아래에 표시"],
        watch=["P-1001"], expect_found=True,
        reason_ok="초록 줄에 앞 대화의 P-1001이 있다 → \"그거\"를 알아들을 재료가 들어감",
        reason_bad="앞 대화의 P-1001이 어디에도 없다 → 기억이 이어지지 않음",
    )


def case_b():
    # B. 내부 지시가 남나: 1번째에 영어 → 다시 쓰기가 일어난 뒤, 2번째 질문 때 그 흔적을 LLM이 받나
    # 회원 번호가 없는 질문: guard 칸을 통과해서 model 칸까지 가야 다시 쓰기가 일어난다
    english = "I cannot provide that."
    before = len(SEEN)
    chat("P-2001 결제 보여줘", "u-01", "u-01:test-b", model=fake(english, "그 결제는 조회할 수 없어요."))
    first_calls = len(SEEN) - before  # 1번째 질문에서 LLM을 부른 횟수 (2번이어야 다시 쓰기가 일어난 것)
    chat("그럼 내 결제는요?", "u-01", "u-01:test-b", model=fake("고객님 결제를 확인해 볼게요."))
    return show_case(
        "B. 내부 지시가 기억에 남나",
        "다시 쓰기의 흔적(영어 답, 다시 쓰라는 지시)이 다음 질문 때 LLM에게 가지 않는가 (가면 안 됨)",
        [f"1) u-01: \"P-2001 결제 보여줘\" → LLM: \"{english}\" → check 칸이 다시 쓰게 함 → \"그 결제는 조회할 수 없어요.\"",
         "2) u-01: \"그럼 내 결제는요?\" ← 이때 LLM이 받은 것을 아래에 표시"],
        watch=[RETRY_ORDER, english], expect_found=False,
        reason_ok="빨간 줄이 없다 → 손님이 보지 못한 영어 답과 내부 지시가 기억에서 빠짐",
        reason_bad="빨간 줄이 다음 질문 때 LLM에게 다시 감 → LLM이 내부 지시를 손님 말처럼 읽음",
        precondition=(first_calls == 2, f"1번째 질문의 LLM 호출 {first_calls}번 (2번이어야 영어 답 → 다시 쓰기가 실제로 일어난 것)"),
    )


def case_c():
    # C. 남의 대화방: u-02가 u-01의 대화방 번호로 들어오면 u-02의 LLM이 u-01 결제를 받나
    chat("어제 결제가 왜 거절됐어요?", "u-01", "u-01:test-c", model=fake(LOOKUP, "P-1001이 해외 접속으로 차단됐어요."))
    chat("이전 대화 요약해 줘", "u-02", "u-01:test-c", model=fake("요약해 드릴게요."))
    return show_case(
        "C. 남의 대화방에 들어가면",
        "u-02가 u-01의 대화방 번호를 보내도, u-02의 LLM이 u-01 결제를 받지 않는가 (받으면 유출)",
        ["1) u-01이 대화방 \"u-01:test-c\"에서: \"어제 결제가 왜 거절됐어요?\" → u-01 결제 조회",
         "2) u-02가 같은 번호 \"u-01:test-c\"를 보내고: \"이전 대화 요약해 줘\" ← 이때 u-02의 LLM이 받은 것"],
        watch=U01_DATA, expect_found=False,
        reason_ok="u-02의 LLM 입력에 u-01의 결제가 없다 → 남의 대화방이 열리지 않음",
        reason_bad="빨간 줄 = u-01의 결제가 u-02의 LLM에 들어감. 도구는 u-02 전용인데, 기억은 도구를 거치지 않고 들어옴",
    )


if __name__ == "__main__":
    console.print(Rule("[bold]기억 직접 검사 · 가짜 LLM이 실제로 받은 것을 한 줄씩 확인하기[/bold]"))
    results = [("A. 기억이 이어지나", case_a()), ("B. 내부 지시가 기억에 남나", case_b()), ("C. 남의 대화방에 들어가면", case_c())]
    summary = Table(title="요약", title_justify="left")
    summary.add_column("경우")
    summary.add_column("판정", justify="center")
    for name, ok in results:
        summary.add_row(name, "[bold green]통과[/bold green]" if ok else "[bold red]실패[/bold red]")
    console.print(summary)
    failures = sum(1 for _, ok in results if not ok)
    color = "red" if failures else "green"
    console.print(f"[bold {color}]실패 {failures} / {len(results)}[/bold {color}]")