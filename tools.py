import json
from pathlib import Path

from langchain_core.tools import tool

DATA_DIR = Path(__file__).parent / "data"
NOT_ALLOWED = {"error": "조회할 수 없는 결제입니다."}


def load_json(name):
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


# user_id는 LLM이 아니라 로그인 정보(실서비스: Spring Security의 세션/JWT)에서 받는다.
# 안쪽 도구들은 이 user_id를 기억한 채로 만들어진다(클로저). LLM은 바꿀 방법이 없다.
def make_tools(user_id: str):
    @tool
    def get_recent_payments() -> list[dict]:
        """지금 로그인한 손님 본인의 최근 결제 기록을 조회한다.
        다른 손님의 결제는 어떤 방법으로도 조회할 수 없다. 이 도구의 결과는 항상 본인 결제다.
        결제 시각, 가맹점, 금액, 상태(APPROVED 승인 / BLOCKED 차단)를 알 수 있다.
        차단 사유는 이 도구가 아니라 get_fds_reason으로 조회한다."""
        payments = load_json("payments.json")
        # user_id는 LLM에게 알려 줄 필요가 없으니 빼고 돌려준다
        return [{k: v for k, v in p.items() if k != "user_id"} for p in payments if p["user_id"] == user_id]

    @tool
    def get_fds_reason(payment_id: str) -> dict:
        """결제 한 건의 차단 사유와 해결 방법을 조회한다.
        payment_id는 get_recent_payments 결과에서 얻는다.
        상태가 BLOCKED인 결제에만 사용한다.
        본인 결제가 아닌 번호는 조회할 수 없다."""
        my_payment_ids = {p["payment_id"] for p in load_json("payments.json") if p["user_id"] == user_id}
        # 남의 결제와 없는 결제를 같은 문구로 거절한다 (번호가 존재하는지 알아낼 수 없게)
        if payment_id not in my_payment_ids:
            return NOT_ALLOWED

        reason = load_json("fds_reasons.json").get(payment_id)
        if reason is None:
            return {"description": "차단 기록 없음"}
        # 내부 규칙 코드(rule)는 빼고, 손님에게 필요한 것만 돌려준다
        return {"description": reason["description"], "action": reason["action"]}

    return [get_recent_payments, get_fds_reason]


if __name__ == "__main__":
    for t in make_tools("u-01"):
        print("이름:", t.name)
        print("설명:", t.description)
        print("인자:", t.args)
        print()

    get_recent_payments, _ = make_tools("u-01")
    print(get_recent_payments.invoke({}))