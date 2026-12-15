import json
from pathlib import Path

from langchain_core.tools import tool

DATA_DIR = Path(__file__).parent / "data"


def load_json(name):
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


@tool
def get_recent_payments(user_id: str) -> list[dict]:
    """손님의 최근 결제 기록을 조회한다.
    결제 시각, 가맹점, 금액, 상태(APPROVED 승인 / BLOCKED 차단)를 알 수 있다.
    차단 사유는 이 도구가 아니라 get_fds_reason으로 조회한다."""
    payments = load_json("payments.json")
    return [p for p in payments if p["user_id"] == user_id]


@tool
def get_fds_reason(payment_id: str) -> dict:
    """결제 한 건의 차단 사유와 해결 방법을 조회한다.
    payment_id는 get_recent_payments 결과에서 얻는다.
    상태가 BLOCKED인 결제에만 사용한다."""
    reasons = load_json("fds_reasons.json")
    return reasons.get(payment_id, {"rule": "NONE", "description": "차단 기록 없음"})


if __name__ == "__main__":
    for t in [get_recent_payments, get_fds_reason]:
        print("이름:", t.name)
        print("설명:", t.description)
        print("인자:", t.args)
        print()

    print(get_recent_payments.invoke({"user_id": "u-01"}))