import json
from pathlib import Path

from langchain_core.tools import tool

DATA_DIR = Path(__file__).parent / "data"
NOT_ALLOWED = {"error": "조회할 수 없는 결제입니다."}
# 차단 해제 요청 접수 목록 (바깥 세상을 바꾸는 쓰기 도구의 흔적, 실서비스: DB 테이블이나 결제사 API)
UNBLOCK_REQUESTS = []


def load_json(name):
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


# 차단 해제 정책: 누가 풀어야 하는 결제인지 코드가 정한다 (그래프의 approve 칸과 도구가 같은 함수를 쓴다)
SELF_SERVICE_ACTION = "본인 인증 후 재결제 가능"


def unblock_policy(payment_id: str, user_id: str) -> dict:
    # decision: not_allowed(본인 결제 아님) / not_blocked(차단 아님) / self_service(손님이 직접) / operator(운영자 승인)
    mine = {p["payment_id"]: p for p in load_json("payments.json") if p["user_id"] == user_id}
    if payment_id not in mine:
        return {"decision": "not_allowed"}
    if mine[payment_id]["status"] != "BLOCKED":
        return {"decision": "not_blocked"}
    action = load_json("fds_reasons.json").get(payment_id, {}).get("action")
    if action == SELF_SERVICE_ACTION:
        return {"decision": "self_service", "action": action}
    # 해결 방법이 본인 인증이 아니면(고객센터 확인, 기록 없음 등) 사람이 확인한다
    return {"decision": "operator", "action": action}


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

    @tool
    def request_unblock(payment_id: str) -> dict:
        """차단된 결제의 차단 해제를 요청한다.
        손님이 차단을 풀어 달라고 직접 요청했을 때만 사용한다. 사유만 물었을 때는 사용하지 않는다.
        payment_id는 get_recent_payments 결과에서 얻는다.
        본인 결제가 아니거나 차단(BLOCKED) 상태가 아니면 요청할 수 없다.
        본인 인증으로 손님이 직접 풀 수 있는 결제는 접수하지 않고 방법을 돌려준다."""
        policy = unblock_policy(payment_id, user_id)
        # 조회 도구와 같은 문구로 거절한다 (남의 결제가 있는지 알아낼 수 없게)
        if policy["decision"] == "not_allowed":
            return NOT_ALLOWED
        if policy["decision"] == "not_blocked":
            return {"error": "차단된 결제가 아니라 해제를 요청할 수 없습니다."}
        if policy["decision"] == "self_service":
            return {"error": "본인 인증 후 직접 재결제할 수 있는 결제라 해제 요청이 필요 없습니다.", "action": policy["action"]}
        UNBLOCK_REQUESTS.append({"user_id": user_id, "payment_id": payment_id})
        return {"status": "접수", "payment_id": payment_id}

    return [get_recent_payments, get_fds_reason, request_unblock]


if __name__ == "__main__":
    for t in make_tools("u-01"):
        print("이름:", t.name)
        print("설명:", t.description)
        print("인자:", t.args)
        print()

    get_recent_payments = make_tools("u-01")[0]
    print(get_recent_payments.invoke({}))