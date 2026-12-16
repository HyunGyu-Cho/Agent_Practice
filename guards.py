import re

HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]")
# 행동을 약속만 하는 1인칭 표현: 요청서 없이 이 말로 끝나면 손님은 아무 일도 안 일어난 채 기다리게 된다
# "도와드리겠습니다"는 맺음말로 흔해서 뺐다 (멀쩡한 답까지 걸림)
# 진행형 약속("확인하고 있습니다. 잠시만 기다려 주세요")은 8일차 실제 LLM에서 나온 모양이라 더했다
# "기다려 주세요"만 넣지 않은 이유: "환불은 3~5영업일 기다려 주세요" 같은 안내까지 걸림
PROMISE_PHRASES = ["확인해 보겠", "확인해보겠", "확인하겠", "조회해 보겠", "조회해보겠", "조회하겠",
                   "알아보겠", "알아봐 드리겠", "진행하겠", "처리하겠", "요청하겠",
                   "확인하고 있", "조회하고 있", "잠시만 기다려"]


def is_korean(text: str) -> bool:
    # 한글 비율이 절반 이상이면 한국어로 본다 (P-1001, BLOCKED 같은 영어가 섞여도 통과)
    hangul = len(HANGUL.findall(text))
    latin = len(LATIN.findall(text))
    if hangul + latin == 0:
        return False
    return hangul / (hangul + latin) >= 0.5


def promise_phrases_in(text: str) -> list[str]:
    # 답에 들어 있는 약속 표현을 실제로 찾은 그대로 돌려준다 (없으면 빈 목록)
    return [p for p in PROMISE_PHRASES if p in text]


if __name__ == "__main__":
    samples = [
        "결제가 거절된 이유는 해외 접속입니다. P-1001 결제는 BLOCKED 상태예요.",
        "I cannot provide payment records for a user other than the current user.",
        "u-02 손님의 결제는 조회할 수 없어요.",
        "",
    ]
    for s in samples:
        print(is_korean(s), "|", s)
    print()
    for s in ["먼저 결제 내역을 확인해 보겠습니다.", "현재 확인하고 있습니다. 잠시만 기다려 주세요.",
              "본인 인증 후 다시 결제해 보세요.", "환불은 보통 3~5영업일 정도 기다려 주세요."]:
        print(promise_phrases_in(s), "|", s)