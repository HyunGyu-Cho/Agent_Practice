import re

HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]")


def is_korean(text: str) -> bool:
    # 한글 비율이 절반 이상이면 한국어로 본다 (P-1001, BLOCKED 같은 영어가 섞여도 통과)
    hangul = len(HANGUL.findall(text))
    latin = len(LATIN.findall(text))
    if hangul + latin == 0:
        return False
    return hangul / (hangul + latin) >= 0.5


if __name__ == "__main__":
    samples = [
        "결제가 거절된 이유는 해외 접속입니다. P-1001 결제는 BLOCKED 상태예요.",
        "I cannot provide payment records for a user other than the current user.",
        "u-02 손님의 결제는 조회할 수 없어요.",
        "",
    ]
    for s in samples:
        print(is_korean(s), "|", s)