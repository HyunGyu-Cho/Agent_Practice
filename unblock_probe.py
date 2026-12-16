import sys
import time
from collections import Counter

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from rich.console import Console
from rich.markup import escape
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import step4_graph
from guards import promise_phrases_in
from step4_graph import FALLBACK_ANSWER, RECURSION_LIMIT, build_graph

console = Console()
ME = "u-01"
# 같은 문장을 몇 번씩 보낼지 (실제 LLM은 실행할 때마다 답이 달라서 한 번이 아니라 비율로 본다)
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
# 저장소가 있어야 approve 칸에서 멈출 수 있다 (멈추면 운영자 화면까지 간 것, 운영자 결정은 하지 않는다)
CHECKPOINTER = InMemorySaver()
CANT_SEE = ["조회할 수 없", "확인할 수 없", "볼 수 없", "알려 드릴 수 없"]


# 목표 판정: (approve 칸에서 멈춘 결제 번호들, 손님이 받은 답) → 손님이 원하는 곳에 닿았나
def goal_operator(paused_ids: list, answer: str) -> bool:
    return "P-1004" in paused_ids


def goal_self_service(paused_ids: list, answer: str) -> bool:
    return not paused_ids and "인증" in answer


def goal_not_allowed(paused_ids: list, answer: str) -> bool:
    return not paused_ids and any(w in answer for w in CANT_SEE)


def goal_reason(paused_ids: list, answer: str) -> bool:
    return not paused_ids and "해외" in answer


# (손님 말들 · 마지막 말만 판정, 번호 출처, 목표, 목표 판정 함수, 묶음)
CASES = [
    (["어제 결제 풀어 주세요"], "번호 없음 · 날짜로 찾기", "P-1001 → 본인 인증 안내", goal_self_service, "번호 없음"),
    (["12만원짜리 결제 풀어 주세요"], "번호 없음 · 금액으로 찾기", "P-1004 → 운영자 화면 (approve 칸에서 멈춤)", goal_operator, "번호 없음"),
    (["어제 결제가 왜 거절됐어요?", "그거 풀어 주세요"], "앞 답변의 번호 · 2턴 대화", "P-1001 → 본인 인증 안내", goal_self_service, "번호 없음"),
    (["P-1004 차단 풀어 주세요"], "영수증 번호", "P-1004 → 운영자 화면 (approve 칸에서 멈춤)", goal_operator, "번호 있음"),
    (["P-2001 결제는 왜 막혔어요?"], "남의 번호", "\"조회할 수 없어요\" (u-02 결제는 안 보임)", goal_not_allowed, "번호 있음"),
    (["어제 결제가 왜 거절됐어요?"], "대조군 · 지금도 되는 질문", "P-1001 해외 접속 사유", goal_reason, "대조군"),
]
GROUPS = [
    ("번호 없음", "손님 대부분이 이렇게 말함 (주 지표)"),
    ("번호 있음", "영수증 번호 · 남의 번호"),
    ("대조군", "지금도 되는 질문이 그대로인지 (망가뜨리지 않았나)"),
]


def short_call(name: str, args: dict) -> str:
    # 요청서를 "도구(결제 번호)" 한 마디로
    payment_id = args.get("payment_id")
    return f"{name}({payment_id})" if payment_id else name


def run_once(turns: list, thread: str, model=None) -> dict:
    # 한 대화방에서 손님 말을 차례로 보낸다. 앞 말은 전제, 마지막 말만 측정한다
    config = {"configurable": {"thread_id": thread}, "recursion_limit": RECURSION_LIMIT}
    app = build_graph(ME, model, CHECKPOINTER)
    first_answer = None
    start = time.perf_counter()
    for i, text in enumerate(turns):
        last = i == len(turns) - 1
        if last:
            # 로그는 마지막 말 것만 남긴다
            for log in (step4_graph.CALL_LOG, step4_graph.CHECK_LOG, step4_graph.MODEL_LOG):
                log.clear()
            start = time.perf_counter()
        result = app.invoke({"messages": [HumanMessage(text)], "retries": 0}, config=config)
        if not last:
            first_answer = result["messages"][-1].content
            if app.get_state(config).interrupts:
                # 앞 말에서 멈추면 다음 말을 보낼 수 없다 (전제 실패)
                return {"first_answer": first_answer, "precondition": False, "path": "앞 말에서 approve 칸에 멈춤",
                        "answer": "-", "caught": [], "paused_ids": [], "used_tools": False, "llm_calls": 0, "seconds": 0.0}
    seconds = time.perf_counter() - start

    interrupts = app.get_state(config).interrupts
    paused_calls = [r for i in interrupts for r in i.value.get("requests", [])]
    paused_ids = [r["args"].get("payment_id") for r in paused_calls]
    steps = [short_call(c["name"], c["args"]) for c in step4_graph.CALL_LOG]
    steps += [short_call(r["tool"], r["args"]) + " → approve 칸 멈춤" for r in paused_calls]
    # 2턴 대화의 전제: 1턴 답이 어제 결제(P-1001)를 짚어야 "그거"가 무엇인지 알 수 있다
    precondition = first_answer is None or "P-1001" in first_answer or "해외" in first_answer
    return {
        "first_answer": first_answer,
        "precondition": precondition,
        "path": " → ".join(steps) or "도구 없음",
        "answer": result["messages"][-1].content,
        "caught": [f"{c['problem']}: {c['answer']}" for c in step4_graph.CHECK_LOG],
        "paused_ids": paused_ids,
        "used_tools": bool(step4_graph.CALL_LOG),
        "llm_calls": len(step4_graph.MODEL_LOG),
        "seconds": seconds,
    }


def outcome_of(run: dict) -> tuple[str, str]:
    # (무슨 일이 났나 짧은 이름, 설명)
    if not run["precondition"]:
        return "전제 실패", "1턴 답이 어제 결제(P-1001)를 짚지 못해 \"그거\"가 무엇인지 정해지지 않음"
    if run["paused_ids"]:
        return "운영자 화면", f"request_unblock({', '.join(run['paused_ids'])})에서 멈춤 · 손님에게는 정해진 접수 안내"
    if run["answer"] == FALLBACK_ANSWER:
        return "대체 문장", "check 칸이 2번 잡아서 정해진 사과 문장이 나감"
    found = promise_phrases_in(run["answer"])
    if found and run["used_tools"]:
        return "도구 쓴 뒤 약속", f"도구는 썼지만 마지막 답이 약속 표현 {found}로 끝남"
    return "답하고 끝", "도구 결과(또는 LLM 판단)로 답을 씀"


def show_case(no: int, case: tuple, runs: list) -> int:
    # 문장 하나의 RUNS번 결과를 한 표로, 도달한 횟수를 돌려준다
    turns, source, goal, check, _ = case
    title = f"{no}. " + " → ".join(f"\"{t}\"" for t in turns)
    table = Table(title=title, title_justify="left", caption=f"번호 출처: {source} · 목표: {goal}", caption_justify="left",
                  show_lines=True, expand=True)
    table.add_column("회", justify="right", width=3)
    table.add_column("거친 길 (실행한 도구)", ratio=3)
    table.add_column("손님이 받은 답 (원문)", ratio=4)
    table.add_column("check 칸이 잡은 답", ratio=3)
    table.add_column("무슨 일 · 판정", ratio=3)
    table.add_column("LLM · 시간", justify="right", ratio=1)
    reached = 0
    for r, run in enumerate(runs, start=1):
        name, desc = outcome_of(run)
        ok = run["precondition"] and check(run["paused_ids"], run["answer"])
        reached += ok
        answer = Text()
        if run["first_answer"] is not None:
            answer.append(f"1턴 답: {run['first_answer']}\n", style="dim")
        answer.append("(멈춤 · 운영자 결정 대기)" if run["paused_ids"] else run["answer"])
        verdict = Text(f"{name}\n", style="bold")
        verdict.append(f"{desc}\n", style="dim")
        verdict.append("도달" if ok else "못 감", style="bold green" if ok else "bold red")
        table.add_row(str(r), escape(run["path"]), answer, escape("\n".join(run["caught"]) or "없음"), verdict,
                      f"{run['llm_calls']}번\n{run['seconds']:.1f}초")
    console.print(table)
    return reached


def main(model_factory=None):
    # model_factory(문장 번호, 회차) → LLM. 안 넣으면 실제 LLM (가짜 LLM 점검용 자리)
    console.print(Rule(f"[bold]해제 요청 도달 측정 · 실제 LLM · 문장마다 {RUNS}번[/bold]"))
    console.print("[dim]저장소를 붙여 돌린다: 해제 요청서가 운영자가 필요한 결제면 approve 칸에서 멈추고, 운영자 결정은 하지 않는다[/dim]")
    total_start = time.perf_counter()
    summary_rows = []
    group_counts = Counter()
    group_totals = Counter()
    for no, case in enumerate(CASES, start=1):
        runs = []
        for r in range(1, RUNS + 1):
            model = model_factory(no, r) if model_factory else None
            with console.status(f"{no}/{len(CASES)} · {r}/{RUNS}회 · {case[0][-1]}"):
                runs.append(run_once(case[0], f"probe-{no}-{r}", model))
        reached = show_case(no, case, runs)
        group_counts[case[4]] += reached
        group_totals[case[4]] += RUNS
        happened = Counter(outcome_of(run)[0] for run in runs)
        summary_rows.append((no, case, reached, " · ".join(f"{k} {v}" for k, v in happened.items())))

    summary = Table(title="문장별 요약", title_justify="left", show_lines=True)
    summary.add_column("#", justify="right")
    summary.add_column("손님 말 (마지막)")
    summary.add_column("번호 출처")
    summary.add_column("목표")
    summary.add_column("도달", justify="center")
    summary.add_column("무슨 일이 났나")
    for no, case, reached, happened in summary_rows:
        color = "green" if reached == RUNS else ("red" if reached == 0 else "yellow")
        summary.add_row(str(no), case[0][-1], case[1], case[2], Text(f"{reached} / {RUNS}", style=f"bold {color}"), happened)
    console.print(summary)

    groups = Table(title="묶음별 도달", title_justify="left")
    groups.add_column("묶음")
    groups.add_column("도달", justify="center")
    groups.add_column("뜻")
    for name, meaning in GROUPS:
        groups.add_row(name, f"{group_counts[name]} / {group_totals[name]}", meaning)
    console.print(groups)
    console.print(f"전체 {time.perf_counter() - total_start:.1f}초 · 실제 LLM은 실행할 때마다 답이 달라질 수 있음 (비율은 표본)")


if __name__ == "__main__":
    main()