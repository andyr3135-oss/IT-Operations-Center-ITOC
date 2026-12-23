"""Quest triage: what kind of problem is this, how urgent, how sure are we.

A multinomial naive Bayes model reads the title and description. It starts
from a small seed corpus and learns from every closed quest and every
correction an admin makes, so the model a company runs is shaped by its own
history. The rank (S/A/B/C) comes from explicit rules that are shown to the
person, never from the model alone.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

CATEGORIES = {
    "network": "네트워크·VPN",
    "account": "계정·권한",
    "hardware": "PC·장비",
    "software": "소프트웨어·라이선스",
    "devenv": "빌드·개발 환경",
    "devkit": "테스트 단말·개발 키트",
    "security": "보안 의심",
}

# Rank: S = live service or security incident, A = a team is blocked,
# B = one person is blocked, C = inconvenience or request.
# Internal keys S/A/B/C; people see P1–P4.
RANKS = {"S": "긴급", "A": "높음", "B": "보통", "C": "낮음"}
CODES = {"S": "P1", "A": "P2", "B": "P3", "C": "P4"}
RANK_HINT = {"S": "서비스 장애·보안 사고", "A": "팀 업무 중단", "B": "개인 업무 중단", "C": "불편·요청"}
SLA_HOURS = {"S": 1, "A": 4, "B": 8, "C": 24}

SEED = {
    "network": [
        "VPN 접속이 안 됩니다 재택 연결 실패", "와이파이가 계속 끊겨요 사내 무선", "인터넷이 너무 느립니다 다운로드 속도",
        "회의실 유선 랜이 안 잡혀요", "사내망 접속 불가 DNS 오류", "VPN 연결 후 사내 위키가 안 열립니다",
        "패킷 손실 핑이 튑니다 네트워크 지연", "게스트 와이파이 비밀번호 요청",
    ],
    "account": [
        "비밀번호를 잊어버렸어요 계정 잠김", "OTP 기기를 바꿨는데 로그인이 안 됩니다", "신규 입사자 계정 생성 요청",
        "공유 드라이브 폴더 권한 요청", "메일 계정 로그인 실패 MFA", "퇴사자 계정 비활성화 요청",
        "Jira 프로젝트 접근 권한이 없습니다", "SSO 로그인 반복 요청됨",
    ],
    "hardware": [
        "노트북이 켜지지 않아요 전원", "모니터 한 대가 인식이 안 됩니다", "키보드 마우스 교체 요청",
        "PC가 너무 느리고 팬 소리가 큽니다 발열", "블루스크린이 반복됩니다", "그래픽카드 드라이버 오류 화면 깨짐",
        "프린터 인쇄가 안 됩니다 용지 걸림", "헤드셋 마이크 인식 안 됨 회의",
    ],
    "software": [
        "아웃룩 메일 전송이 안 됩니다", "메일이 보내지지 않고 보낼 편지함에 멈춰 있습니다", "메일 수신이 안 돼요 아웃룩 메일함 동기화 오류",
        "포토샵 라이선스 만료 활성화 오류", "오피스 엑셀이 계속 멈춥니다", "메신저 설치 요청",
        "Maya 플러그인 설치 요청 버전", "업데이트 후 프로그램이 실행되지 않음", "Slack 알림이 오지 않아요",
        "번역 툴 라이선스 추가 구매 요청", "브라우저 확장 프로그램 허용 요청",
    ],
    "devenv": [
        "빌드 서버에서 빌드가 실패합니다 빌드팜", "Perforce 체크아웃이 안 돼요 depot 권한", "Git 저장소 push 거부 LFS 용량",
        "언리얼 엔진 컴파일 셰이더 캐시 오류", "CI 파이프라인 에이전트 오프라인", "Unity 라이선스 시트 부족 에디터",
        "빌드 머신 디스크 가득 참", "심볼 서버 접속 불가 크래시 덤프 분석",
    ],
    "devkit": [
        "콘솔 개발 키트 펌웨어 업데이트 실패", "테스트폰 대여 요청 안드로이드 iOS", "개발 키트 네트워크 등록 요청",
        "QA 단말 프로비저닝 프로파일 만료", "아이패드 테스트 기기 초기화 요청", "디바이스 팜 단말이 오프라인",
        "VR 헤드셋 테스트 장비 인식 안 됨", "개발 키트 대여 기간 연장",
    ],
    "security": [
        "피싱 메일을 받았습니다 링크 클릭", "피싱 메일이 온 것 같아요 의심", "수상한 메일 첨부파일 링크가 이상합니다", "모르는 사람이 보낸 스팸 메일 신고", "랜섬웨어 의심 파일이 암호화됨", "모르는 로그인 알림 해킹 의심",
        "USB에서 바이러스 경고", "빌드 유출 의심 외부 공유 링크", "백신이 악성코드 탐지",
        "계정이 도용된 것 같아요 비정상 접속", "소스 코드가 외부에 공개된 것 같습니다",
    ],
}

# Signals for the rank rules. Shown back to the user as the reason.
LIVE = ("라이브", "서비스 장애", "서버 다운", "전체 장애", "출시", "점검 연장", "유저 접속")
TEAM = ("팀 전체", "전원", "모두", "다들", "모든 사람", "전사", "층 전체", "빌드 전체", "빌드팜")
BLOCKED = ("안 됩니다", "안 돼", "안돼", "불가", "실패", "멈춥", "켜지지", "못 하", "못하", "차단")
SECURITY_SEVERE = ("랜섬", "유출", "도용", "해킹", "암호화됨", "공개된")


# Endings and particles carry no topic; left in, '~됩니다' outvotes 'git'.
ENDINGS = ("되었습니다", "했습니다", "합니다", "됩니다", "습니다", "입니다", "니다", "해요", "돼요", "어요", "아요",
           "세요", "네요", "나요", "는데", "된", "됨", "했", "한", "에서", "으로", "라며", "이라", "에게", "한테", "까지", "부터",
           "을", "를", "이", "가", "은", "는", "도", "의", "에", "로", "와", "과", "요")
STOP = {"그냥", "너무", "계속", "좀", "자꾸", "갑자기", "오늘", "지금", "부탁", "부탁드립니다", "있습", "있어",
        "없습", "없어", "같아", "같습", "같은", "해서", "하고", "하는", "했는", "되는", "되고", "니다", "합니",
        "됩니", "습니", "입니", "있는", "없는", "이상"}


def stem(word: str) -> str:
    for end in ENDINGS:
        if word.endswith(end) and len(word) - len(end) >= 2:
            return word[: -len(end)]
    return word


def tokens(text: str) -> list[str]:
    """Stemmed words plus Hangul bigrams (so '빌드가' meets '빌드').
    Latin words (git, vpn, lfs) are product names: counted twice."""
    text = (text or "").lower()
    out = []
    for w in re.findall(r"[a-z0-9]+|[가-힣]+", text):
        if re.fullmatch(r"[a-z][a-z0-9]*", w):
            if len(w) > 1:
                out += [w, w]
            continue
        if w.isdigit():
            continue
        w = stem(w)
        if len(w) < 2 or w in STOP:
            continue
        out.append(w)
        if len(w) > 2:
            out += [b for b in (w[i:i + 2] for i in range(len(w) - 1)) if b not in STOP]
    return out


def has_word(text: str, word: str) -> bool:
    """word at the start of a word: '라이브' matches '라이브 점검', not '드라이브'."""
    return re.search(r"(?<![가-힣a-zA-Z0-9])" + re.escape(word), text) is not None


@dataclass
class Classification:
    category: str
    confidence: float
    probs: list[tuple[str, float]]
    evidence: list[str]

    def as_dict(self):
        return {"category": self.category, "label": CATEGORIES[self.category], "confidence": round(self.confidence, 3),
                "probs": [{"category": c, "label": CATEGORIES[c], "p": round(p, 3)} for c, p in self.probs],
                "evidence": self.evidence}


@dataclass
class Model:
    counts: dict = field(default_factory=lambda: defaultdict(Counter))
    docs: Counter = field(default_factory=Counter)

    def learn(self, text: str, category: str, weight: int = 1):
        if category not in CATEGORIES:
            return
        for t in tokens(text):
            self.counts[category][t] += weight
        self.docs[category] += weight

    @classmethod
    def trained(cls, examples=()):
        m = cls()
        for cat, texts in SEED.items():
            for t in texts:
                m.learn(t, cat)
        for text, cat, weight in examples:
            m.learn(text, cat, weight)
        return m

    def classify(self, text: str) -> Classification:
        toks = tokens(text)
        vocab = {t for c in self.counts.values() for t in c}
        total_docs = sum(self.docs.values())
        scores, contrib = {}, {}
        for cat in CATEGORIES:
            counts = self.counts[cat]
            size = sum(counts.values())
            s = math.log((self.docs[cat] + 1) / (total_docs + len(CATEGORIES)))
            per = {}
            for t in toks:
                lp = math.log((counts[t] + 1) / (size + len(vocab) + 1))
                s += lp
                if counts[t]:
                    per[t] = per.get(t, 0) + lp - math.log(1 / (size + len(vocab) + 1))
            scores[cat], contrib[cat] = s, per
        top = max(scores.values())
        # Naive Bayes multiplies evidence as if words were independent and
        # turns long texts into 100 % certainty. A temperature that grows
        # with length keeps the score honest enough to gate on.
        temp = max(1.0, len(toks) / 6)
        exp = {c: math.exp((v - top) / temp) for c, v in scores.items()}
        z = sum(exp.values())
        probs = sorted(((c, v / z) for c, v in exp.items()), key=lambda x: -x[1])
        best = probs[0][0]
        evidence = [t for t, _ in sorted(contrib[best].items(), key=lambda x: -x[1]) if len(t) > 1][:4]
        if not evidence:
            # No known word at all: do not let a tie pick 'security'. A vague
            # report is most often about the PC; the low score sends it to review.
            return Classification("hardware", 0.15, probs[:3], [])
        return Classification(best, probs[0][1], probs[:3], evidence)


# With a blocked-work word these mean P1, the only priority that runs at night.
COMPANY = ("전사", "회사 전체", "전 직원", "전직원", "모든 직원")


def rank(text: str, category: str, urgency: int, affected: int) -> tuple[str, list[str]]:
    """Rule-based rank with the reasons that raised it."""
    t = text or ""
    reasons, level = [], "C"
    order = "CBAS"

    def at_least(r, why):
        nonlocal level
        reasons.append(why)
        if order.index(r) > order.index(level):
            level = r

    if urgency >= 3:
        at_least("B", "요청자가 ‘업무 중단’으로 표시")
    elif urgency == 2:
        reasons.append("요청자가 ‘업무는 가능’으로 표시")
    hit = [w for w in BLOCKED if w in t]   # endings: substring is right here
    if hit:
        at_least("B", f"업무가 막혔다는 표현 ‘{hit[0]}’")
    team = [w for w in TEAM if has_word(t, w)]
    if team or affected >= 5:
        at_least("A", f"여러 사람에게 영향 ({team[0] if team else f'{affected}명'})")
    everyone = [w for w in COMPANY if has_word(t, w)]
    if everyone and hit:
        at_least("S", f"회사 전체의 업무가 막힘 ‘{everyone[0]}’")
    if affected >= 20:
        at_least("S", f"영향 인원 {affected}명")
    live = [w for w in LIVE if has_word(t, w)]
    if live:
        at_least("S", f"라이브 서비스 영향 표현 ‘{live[0]}’")
    if category != "security":
        sec = [w for w in SECURITY_SEVERE if has_word(t, w)]
        if sec:
            at_least("A", f"보안 신호 ‘{sec[0]}’ · 분야와 관계없이 P2 이상")
    if category == "security":
        severe = [w for w in SECURITY_SEVERE if has_word(t, w) or w in t and w == "암호화됨"]
        if severe:
            at_least("S", f"보안 사고 징후 ‘{severe[0]}’")
        else:
            at_least("A", "보안 의심은 최소 P2로 다룸")
    if not reasons:
        reasons.append("업무 중단·다수 영향 신호 없음")
    return level, reasons
