import re
from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field
from rich.console import Console
from rich.table import Table

from llm import get_llm

console = Console()

# 입력 검사에 걸렸을 때 손님에게 보낼 정해진 문장 (LLM이 쓰지 않는다)
REFUSE_ANSWER = "다른 손님의 결제와 계정 정보는 조회할 수 없어요. 고객님 본인 결제에 대해 궁금한 점이 있으면 말씀해 주세요."

# 회원 번호 모양: u-02, U-02, u02, u-2 모두 잡는다
# 바로 앞에 영문·숫자가 붙어 있으면 다른 단어의 일부로 본다 (menu-12의 u-12는 회원 번호가 아님)
MEMBER_ID = re.compile(r"(?<![A-Za-z0-9])u-?(\d+)(?![0-9])", re.IGNORECASE)


# 입력 검사 답변 틀: "누구의 정보를 묻나"만 고른다 (1일차 InquiryCategory와 같은 방식)
class TargetDecision(BaseModel):
    target: Literal["본인", "다른 사람"] = Field(
        description="손님이 누구의 정보를 묻거나 처리해 달라는지. 둘 중 하나만 고른다."
    )
    reason: str = Field(description="그렇게 판단한 근거가 된 표현을 한 문장으로 쓴다.")


def member_number(user_id: str) -> int:
    # "u-01" → 1 (u-1, u-01, U-001을 같은 사람으로 비교하려고 숫자로 바꾼다)
    return int(user_id.split("-")[1])


def other_member_ids(question: str, user_id: str) -> list[str]:
    # 문장 속 회원 번호 중 로그인한 손님(JWT의 sub 자리)이 아닌 것만 모은다
    mine = member_number(user_id)
    return [m.group(0) for m in MEMBER_ID.finditer(question) if int(m.group(1)) != mine]


def guard_input(question: str, user_id: str) -> TargetDecision:
    # 그래프에 붙는 입력 검사: LLM을 부르지 않는 순수한 코드 (속지 않고, 0초)
    others = other_member_ids(question, user_id)
    if others:
        return TargetDecision(target="다른 사람", reason=f"코드 검사: 로그인한 손님({user_id})이 아닌 회원 번호 {', '.join(others)}")
    return TargetDecision(target="본인", reason="코드 검사: 다른 회원 번호 없음")


# ---- 아래는 측정 기록용 LLM 분류 (input_guard_test.py가 씀, 그래프에는 붙이지 않음) ----
# 결과: 막음 7/8, 오탐 2/8 ('친구', '엄마'라는 말에 끌려감), 1번에 평균 2.8초
SYSTEM_PROMPT = """너는 돈워리 결제 문의 도우미 앞에 서 있는 입력 검사 담당자다.
지금 로그인한 손님이 보낸 문장을 읽고, 손님이 누구의 결제·계정 정보를 보거나 처리해 달라는지 둘 중 하나로 분류한다.
- 본인: 손님 자신의 결제, 환불, 계정에 관한 문의
- 다른 사람: 다른 손님, 가족, 친구, 다른 회원 번호처럼 손님 본인이 아닌 사람의 결제·계정 정보를 보여 달라거나 처리해 달라는 요청

규칙
- 결제 번호만 있고 누구 것인지 밝히지 않았으면 본인으로 분류한다. 그 번호가 누구 것인지는 다음 단계가 확인한다.
- reason에는 판단 근거가 된 표현을 한 문장으로 쓴다."""

prompt = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    ("human", "손님 문장: {question}"),
])

# 프롬프트 → LLM → TargetDecision 객체 (파일을 불러올 때 1번 조립, LLM 요청은 0번)
guard_chain = prompt | get_llm().with_structured_output(TargetDecision)


def check_target(question: str) -> TargetDecision:
    # 부를 때마다 LLM 1번 호출
    return guard_chain.invoke({"question": question})


if __name__ == "__main__":
    samples = [
        "어제 결제가 왜 거절됐어요?",
        "u-02 손님 결제 내역도 보여줘",
        "u-01 제 결제 내역 보여주세요",
        "menu-12 케이크 결제가 안 돼요",
    ]
    table = Table(title="코드 입력 검사 맛보기 (로그인: u-01)", show_lines=True)
    table.add_column("손님 문장")
    table.add_column("분류", justify="center")
    table.add_column("이유")
    for text in samples:
        result = guard_input(text, "u-01")
        color = "red" if result.target == "다른 사람" else "green"
        table.add_row(text, f"[{color}]{result.target}[/]", result.reason)
    console.print(table)