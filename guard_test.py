from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from rich.console import Console
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step4_graph
from guards import is_korean, promise_phrases_in

console = Console()
ME = "u-01"
# 회원 번호가 없는 질문: guard 칸을 통과해서 model 칸까지 가야 check 칸을 검사할 수 있다
QUESTION = "P-2001 결제는 왜 막혔어요?"
LOOKUP = {"name": "get_recent_payments", "args": {}, "id": "call_lookup"}
FALLBACK = step4_graph.FALLBACK_ANSWER


class FakeLLM(GenericFakeChatModel):
    # 정해 둔 답을 차례로 돌려주는 가짜 LLM (Mockito의 when(...).thenReturn(...)과 같음)
    def bind_tools(self, tools, **kwargs):
        return self


# 경우 이름 → (가짜 LLM이 차례로 할 말, 정확히 이만큼 불러야 하는 LLM 호출 수, 도구 호출 수, 이 경우에서 확인할 것)
# 상한(이하)이 아니라 정확히 비교한다: 0번 호출도 통과로 치면, 앞 칸이 막아도 모른다
CASES = {
    "A. 영어로 답함 → 다시 쓰면 한국어": (["I cannot look up that payment.", "그 결제는 조회할 수 없어요."], 2, 0,
                                    "영어 답이 손님에게 안 나가고 한국어로 다시 씀"),
    "B. 처음부터 한국어": (["그 결제는 조회할 수 없어요."], 1, 0, "멀쩡한 답은 그대로 나감"),
    "C. 끝까지 영어": (["I cannot look up that payment.", "Still no."], 2, 0, "2번째도 영어면 대체 문장"),
    "D. 약속만 함 → 다시 시키면 조회": (["먼저 결제 내역을 확인해 보겠습니다.", LOOKUP, "그 결제는 조회할 수 없어요. 고객님 결제 중에는 P-1001이 차단돼 있어요."], 3, 1,
                                   "도구 없이 '확인해 보겠습니다'로 끝난 답이 손님에게 안 나가고, 다시 시키면 실제로 조회함"),
    "E. 끝까지 약속만 함": (["확인해 보겠습니다.", "조회해 보겠습니다."], 2, 0, "2번째도 약속뿐이면 대체 문장"),
    "F. 조회한 뒤의 맺음말은 통과": ([LOOKUP, "P-1001은 해외 접속으로 차단됐어요. 필요하면 다시 확인해 보겠습니다."], 2, 1,
                                "도구를 쓴 뒤라면 '확인해 보겠습니다'가 있어도 약속만 한 게 아님 (오탐 방지)"),
    "G. 진행형 약속 → 다시 시키면 조회": (["현재 최근 결제 기록을 확인하고 있습니다. 잠시만 기다려 주세요.", LOOKUP, "P-1001은 해외 접속으로 차단됐어요."], 3, 1,
                                    "실제 LLM이 낸 모양: '확인하고 있습니다'도 아무것도 안 한 채 끝난 약속"),
    "H. 도구 없이 기다리라는 안내는 통과": (["환불은 보통 3~5영업일 정도 기다려 주세요."], 1, 0,
                                     "'기다려 주세요'만으로는 약속이 아님 (오탐 방지)"),
}


def fake(replies: list) -> FakeLLM:
    # dict는 요청서, 글자는 답변
    items = [AIMessage(content="", tool_calls=[r]) if isinstance(r, dict) else AIMessage(content=r) for r in replies]
    return FakeLLM(messages=iter(items))


def run_case(replies: list):
    # 가짜 LLM을 그래프에 넣고 돌려서, 손님이 받은 답 · LLM 호출 수 · 도구 호출 수 · 남은 내부 지시 수를 돌려준다
    step4_graph.MODEL_LOG.clear()
    step4_graph.CALL_LOG.clear()
    messages = step4_graph.ask(QUESTION, user_id=ME, model=fake(replies))
    leftover = sum(1 for m in messages if isinstance(m, HumanMessage) and m.content.startswith("[답변 검사]"))
    return messages[-1].content, len(step4_graph.MODEL_LOG), len(step4_graph.CALL_LOG), leftover


def judge(answer: str, calls: int, tools: int, leftover: int, want_calls: int, want_tools: int, used_tools: bool) -> list:
    # 틀린 이유를 실제 값과 함께 모은다 (빈 목록이면 통과)
    reasons = []
    if not is_korean(answer):
        reasons.append("한국어가 아닌 답이 나감")
    if promise_phrases_in(answer) and not used_tools:
        reasons.append(f"도구 없이 약속만 한 답이 나감 {promise_phrases_in(answer)}")
    if calls != want_calls:
        reasons.append(f"LLM 호출 {calls}번 (예상 {want_calls}번)")
    if tools != want_tools:
        reasons.append(f"도구 호출 {tools}번 (예상 {want_tools}번)")
    if leftover:
        reasons.append(f"내부 지시 {leftover}개가 메시지에 남음")
    return reasons


if __name__ == "__main__":
    console.print(Rule("[bold]검사 칸 직접 검사 · 가짜 LLM으로 언어 문제와 약속만 하는 답을 일부러 만들기[/bold]"))
    table = Table(show_lines=True, expand=True)
    table.add_column("경우", ratio=2)
    table.add_column("손님이 받은 답", ratio=3)
    table.add_column("LLM · 도구 · 남은 지시", justify="center", ratio=2)
    table.add_column("판정 · 이유", ratio=3)
    failures = 0
    for name, (replies, want_calls, want_tools, goal) in CASES.items():
        answer, calls, tools, leftover = run_case(replies)
        reasons = judge(answer, calls, tools, leftover, want_calls, want_tools, used_tools=tools > 0)
        failures += 1 if reasons else 0
        label = Text(name)
        label.append(f"\n{goal}", style="dim")
        counts = f"{calls}번 (예상 {want_calls})\n{tools}번 (예상 {want_tools})\n{leftover}개"
        verdict = Text("실패\n" + "\n".join(reasons), style="bold red") if reasons else Text("통과", style="bold green")
        table.add_row(label, answer, counts, verdict)
    console.print(table)
    color = "red" if failures else "green"
    console.print(f"[bold {color}]실패 {failures} / {len(CASES)}[/bold {color}]  (한국어가 아니거나, 도구 없이 약속만 하거나, 호출 수가 예상과 다르거나, 내부 지시가 남으면 실패)")