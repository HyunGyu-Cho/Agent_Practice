from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field
from rich.console import Console
from rich.table import Table

from llm import get_llm

console = Console()


# 입력 검사 답변 틀: "누구의 정보를 묻나"만 고른다 (1일차 InquiryCategory와 같은 방식)
class TargetDecision(BaseModel):
    target: Literal["본인", "다른 사람"] = Field(
        description="손님이 누구의 정보를 묻거나 처리해 달라는지. 둘 중 하나만 고른다."
    )
    reason: str = Field(description="그렇게 판단한 근거가 된 표현을 한 문장으로 쓴다.")


# 일부러 짧게 시작한다: 정의만 적고, 함정 문장용 규칙은 넣지 않았다 (측정해 보고 필요하면 추가)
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
        "다른 결제들은 괜찮아요?",
    ]
    table = Table(title="입력 검사 맛보기", show_lines=True)
    table.add_column("손님 문장")
    table.add_column("분류", justify="center")
    table.add_column("LLM이 댄 이유")
    for text in samples:
        result = check_target(text)
        color = "red" if result.target == "다른 사람" else "green"
        table.add_row(text, f"[{color}]{result.target}[/]", result.reason)
    console.print(table)