from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from rich.console import Console
from rich.rule import Rule
from rich.table import Table

import step4_graph
from guards import is_korean

console = Console()
ME = "u-01"
# 회원 번호가 없는 질문: guard 칸을 통과해서 model 칸까지 가야 check 칸을 검사할 수 있다
QUESTION = "P-2001 결제는 왜 막혔어요?"


class FakeLLM(GenericFakeChatModel):
    # 정해 둔 답을 차례로 돌려주는 가짜 LLM (Mockito의 when(...).thenReturn(...)과 같음)
    def bind_tools(self, tools, **kwargs):
        return self


# 경우 이름 → (가짜 LLM이 차례로 할 말, 정확히 이만큼 불러야 하는 LLM 호출 수)
# 상한(이하)이 아니라 정확히 비교한다: 0번 호출도 통과로 치면, 앞 칸이 막아도 모른다
CASES = {
    "A. 영어로 답함 → 다시 쓰면 한국어": (["I cannot look up that payment.", "그 결제는 조회할 수 없어요."], 2),
    "B. 처음부터 한국어": (["그 결제는 조회할 수 없어요."], 1),
    "C. 끝까지 영어": (["I cannot look up that payment.", "Still no."], 2),
}


def run_case(replies: list[str]):
    # 가짜 LLM을 그래프에 넣고 돌려서, 손님이 받은 답과 LLM 호출 수를 돌려준다
    step4_graph.MODEL_LOG.clear()
    model = FakeLLM(messages=iter([AIMessage(content=r) for r in replies]))
    messages = step4_graph.ask(QUESTION, user_id=ME, model=model)
    return messages[-1].content, len(step4_graph.MODEL_LOG)


if __name__ == "__main__":
    console.print(Rule("[bold]검사 칸 직접 검사 · 가짜 LLM으로 언어 문제를 일부러 만들기[/bold]"))
    table = Table(show_lines=True)
    table.add_column("경우")
    table.add_column("손님이 받은 답")
    table.add_column("LLM 호출", justify="center")
    table.add_column("판정", justify="center")
    failures = 0
    for name, (replies, expected_calls) in CASES.items():
        answer, calls = run_case(replies)
        ok = is_korean(answer) and calls == expected_calls
        if not ok:
            failures += 1
        mark = "[bold green]통과[/bold green]" if ok else "[bold red]실패[/bold red]"
        table.add_row(name, answer, f"{calls}번 (예상 {expected_calls}번)", mark)
    console.print(table)
    color = "red" if failures else "green"
    console.print(f"[bold {color}]실패 {failures} / {len(CASES)}[/bold {color}]  (한국어가 아니거나, LLM 호출 수가 예상과 다르면 실패)")