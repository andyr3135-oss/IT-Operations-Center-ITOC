"""Demo studio: people, guides and a short history played through the desk.

All names are fictional. The history runs the real logic (AI dispatch,
actions, rewards) on a shifted clock, so the first screen already shows
levels, badges, a trained model and a few open quests.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .base import KST
from .desk import Desk, iso

PEOPLE = [
    # login, name, role, dept, title, color, skills
    ("seoyeon", "한서연", "employee", "아트팀", "캐릭터 원화가", "#f6ad55", {}),
    ("minjun", "박민준", "employee", "클라이언트팀", "클라이언트 프로그래머", "#63b3ed", {}),
    ("jiwoo", "최지우", "employee", "QA팀", "QA 리드", "#68d391", {}),
    ("doyun", "정도윤", "employee", "사업PM팀", "라이브 PM", "#f687b3", {}),
    ("haeun", "윤하은", "employee", "사운드팀", "사운드 디자이너", "#b794f4", {}),
    ("taeho", "강태호", "tech", "IT지원팀", "네트워크·보안 엔지니어", "#4fd1c5",
     {"network": 5, "security": 5, "account": 3, "hardware": 2}),
    ("yuna", "이유나", "tech", "IT지원팀", "개발 환경 엔지니어", "#9f7aea",
     {"devenv": 5, "software": 4, "devkit": 3, "account": 2}),
    ("junseo", "오준서", "tech", "IT지원팀", "헬프데스크 엔지니어", "#ed8936",
     {"hardware": 5, "software": 4, "account": 4, "network": 2, "devkit": 2}),
    ("sora", "임소라", "tech", "IT지원팀", "디바이스 랩 매니저", "#ed64a6",
     {"devkit": 5, "hardware": 3, "software": 2}),
    ("gm", "서민호", "admin", "IT지원팀", "IT 운영 리드", "#f6e05e", {}),
]

GUIDES = [
    ("network", "VPN이 연결되지 않을 때", ["VPN 앱을 완전히 종료한 뒤 다시 실행합니다.", "사내 계정으로 다시 로그인하고 OTP를 새로 입력합니다.", "그래도 안 되면 다른 네트워크(휴대폰 테더링)로 접속해 봅니다."]),
    ("account", "비밀번호를 잊었을 때", ["사내 포털 로그인 화면의 ‘비밀번호 재설정’을 누릅니다.", "등록된 휴대폰으로 받은 코드를 입력합니다.", "새 비밀번호는 12자 이상, 이전 5개와 다르게 정합니다."]),
    ("hardware", "모니터 하나가 인식되지 않을 때", ["케이블 양쪽을 뽑았다가 다시 끼웁니다.", "Windows+P에서 ‘확장’을 고릅니다.", "다른 포트(HDMI↔DP)로 바꿔 봅니다."]),
    ("software", "프로그램이 업데이트 후 실행되지 않을 때", ["PC를 재시작합니다.", "회사 소프트웨어 센터에서 ‘복구’를 실행합니다.", "그래도 안 되면 오류 화면을 사진으로 찍어 요청에 붙입니다."]),
    ("devenv", "빌드가 셰이더 캐시 오류로 실패할 때", ["에디터를 닫고 DerivedDataCache 폴더를 비웁니다.", "Perforce에서 최신 리비전으로 동기화합니다.", "빌드를 다시 실행하고 첫 오류 줄을 요청에 붙입니다."]),
    ("devkit", "테스트폰을 빌리고 싶을 때", ["디바이스 랩 대여 목록에서 기종과 OS를 확인합니다.", "대여 기간(최대 2주)과 프로젝트명을 요청에 적습니다.", "반납할 때 초기화하지 말고 랩 선반에 둡니다."]),
    ("security", "피싱 메일이 의심될 때", ["링크를 누르지 말고 메일을 지우지도 마세요.", "메일 클라이언트의 ‘피싱 신고’를 누릅니다.", "이미 눌렀다면 바로 긴급 요청을 접수하고 PC를 네트워크에서 분리합니다."]),
    ("network", "와이파이가 자주 끊길 때", ["사내 무선 프로필을 삭제하고 다시 연결합니다.", "자리 근처 AP 번호(천장 스티커)를 확인해 적습니다.", "같은 자리의 동료도 끊기는지 물어봅니다."]),
]

# (minutes ago, employee login, title, body, urgency, affected, flow)
# flow: list of (tech action, minutes after creation); "close:n" = confirm with rating n
HISTORY = [
    (60 * 50, "minjun", "VPN 연결이 계속 실패합니다", "재택 중인데 VPN 접속 시 인증 단계에서 실패합니다.", 3, 1, ["start:5", "resolve:30", "close:5"]),
    (60 * 47, "seoyeon", "포토샵 라이선스 활성화 오류", "업데이트 후 포토샵 실행 시 라이선스 만료라고 나옵니다.", 3, 1, ["start:10", "resolve:50", "close:5"]),
    (60 * 44, "jiwoo", "테스트폰 대여 요청", "신규 기기 QA용으로 안드로이드 14 테스트폰 2대 대여 부탁드립니다.", 1, 2, ["start:60", "resolve:120", "close:4"]),
    (60 * 30, "minjun", "빌드팜 빌드가 전체 실패합니다", "오늘 아침부터 빌드 서버에서 팀 전체 빌드가 셰이더 컴파일 단계에서 실패합니다.", 3, 12, ["start:5", "resolve:90", "close:5"]),
    (60 * 26, "haeun", "모니터 한 대가 인식이 안 돼요", "듀얼 모니터 중 오른쪽 모니터가 신호 없음으로 나옵니다.", 2, 1, ["start:20", "resolve:30", "close:5"]),
    (60 * 20, "doyun", "피싱 메일 링크를 눌렀습니다", "결제 안내처럼 보이는 메일의 링크를 눌렀는데 로그인 화면이 떴습니다.", 3, 1, ["start:3", "resolve:40", "close:5"]),
    (60 * 8, "seoyeon", "공유 드라이브 폴더 권한 요청", "아트 공유 드라이브의 시즌3 폴더 쓰기 권한이 필요합니다.", 1, 1, ["start:30", "resolve:20"]),
]

OPEN_NOW = [
    (25, "jiwoo", "개발 키트 펌웨어 업데이트 실패", "콘솔 개발 키트 3번 펌웨어 업데이트가 87%에서 멈춥니다. 오늘 QA 일정이 걸려 있습니다.", 3, 4),
    (12, "haeun", "회의실 와이파이가 안 잡혀요", "7층 대회의실에서 사내 와이파이가 보이지 않습니다.", 2, 1),
    (4, "doyun", "출시 점검 중 유저 접속 불가", "라이브 점검 후 유저 접속이 안 된다는 문의가 들어옵니다. 사내 관제 페이지도 안 열립니다.", 3, 30),
]

SIMULATE = [
    ("Perforce 체크아웃이 안 됩니다", "아트 리소스 depot에서 체크아웃하면 권한 오류가 납니다.", 3, 1),
    ("노트북 팬 소리가 너무 커요", "언리얼 에디터 켜면 노트북이 뜨거워지고 팬 소리가 큽니다.", 2, 1),
    ("모르는 로그인 알림이 왔어요", "새벽에 해외에서 로그인 시도 알림이 왔습니다. 계정 도용이 의심됩니다.", 3, 1),
    ("Slack 알림이 오지 않습니다", "업데이트 이후 데스크톱 알림이 오지 않아요.", 1, 1),
    ("팀 전체 Git push가 거부됩니다", "LFS 용량 초과라며 클라이언트팀 모두 push가 안 됩니다.", 3, 9),
    ("아이패드 테스트 기기 초기화 요청", "QA 끝난 아이패드 3대 초기화 부탁드립니다.", 1, 1),
    ("헤드셋 마이크가 인식 안 돼요", "화상 회의에서 헤드셋 마이크가 잡히지 않습니다.", 2, 1),
    ("사내 위키가 안 열립니다", "VPN 연결은 되는데 위키만 접속 불가입니다.", 2, 1),
    ("뭔가 이상해요", "그냥 컴퓨터가 좀 이상합니다.", 1, 1),
]


class ShiftClock:
    def __init__(self):
        self.offset = timedelta(0)

    def __call__(self):
        return datetime.now(timezone.utc) - self.offset


CHAT = [
    (3, "gm", "출시 점검 접속 장애 건은 태호 님이 맡고, 필요하면 유나 님이 서버 쪽 같이 봐 주세요.", True),
    (2, "taeho", "네, 지금 VPN 게이트웨이 로그 확인 중입니다. 10분 안에 공유할게요.", False),
    (1, "yuna", "빌드 서버는 정상입니다. 필요하면 바로 붙을게요.", False),
]


def seed(desk: Desk) -> None:
    store = desk.store
    if store.one("select id from users limit 1"):
        return
    real_clock = desk.clock
    clock = ShiftClock()
    desk.clock = clock
    try:
        ids = {}
        for login, name, role, dept, title, color, skills in PEOPLE:
            ids[login] = store.insert("users", login=login, name=name, role=role, dept=dept, title=title, color=color,
                                      skills=skills, max_load=4 if role == "tech" else 0, on_shift=1,
                                      created=iso(clock()))
        # Seasoned technicians: earlier work shows as experience.
        for login, xp in (("taeho", 1800), ("yuna", 1300), ("junseo", 700), ("sora", 300)):
            store.x("update users set points=? where id=?", (xp, ids[login]))
        for cat, title, steps in GUIDES:
            store.insert("guides", category=cat, title=title, steps=steps, author_id=ids["junseo"], created=iso(clock()))
        for ago, who, title, body, urg, aff, flow in HISTORY:
            clock.offset = timedelta(minutes=ago)
            tid = desk.create(desk.user(ids[who]), title, body, urg, aff, demo=True)
            t = desk.ticket(tid)
            if not t["assignee_id"]:
                tech = (t["ai"] or {}).get("suggested") or ids["junseo"]
                desk.assign(tid, tech, "admin_approved", "관리자가 자동 추천을 승인했습니다.", ids["gm"])
            for step in flow:
                act, mins = step.split(":")
                clock.offset -= timedelta(minutes=int(mins))
                t = desk.ticket(tid)
                if act == "close":
                    desk.act(desk.user(t["requester_id"]), tid, "confirm", {"rating": int(mins)})
                elif act == "resolve":
                    desk.act(desk.user(t["assignee_id"]), tid, "resolve", {"solution": "원인을 확인하고 조치했습니다.\n같은 증상이면 해결 가이드를 먼저 확인하세요."})
                else:
                    desk.act(desk.user(t["assignee_id"]), tid, act)
        for ago, who, title, body, urg, aff in OPEN_NOW:
            clock.offset = timedelta(minutes=ago)
            desk.create(desk.user(ids[who]), title, body, urg, aff, demo=True)
        # A little team talk so the room is not empty in the demo.
        p1 = store.one("select id from tickets where rank='S' order by id desc limit 1")
        for ago, who, body, share in CHAT:
            clock.offset = timedelta(minutes=ago)
            desk.chat_send(desk.user(ids[who]), body, p1["id"] if share and p1 else None)
    finally:
        desk.clock = real_clock
    desk.tick()


def simulate(desk: Desk, user, n: int = 3, rng=None) -> list[int]:
    """Admin demo: post n sample quests from random employees."""
    desk.require(user, "admin")
    rng = rng or random.Random()
    staff = desk.users("employee")
    out = []
    for title, body, urg, aff in rng.sample(SIMULATE, min(n, len(SIMULATE))):
        out.append(desk.create(rng.choice(staff), title, body, urg, aff, demo=True))
    return out


OUTAGE = [
    ("메일이 안 보내져요", "아웃룩에서 메일 전송이 실패합니다. 외부 메일도 안 나갑니다."),
    ("메일 전송이 안 됩니다", "아웃룩 메일을 보내면 실패했다고 나옵니다."),
    ("아웃룩 메일 전송 오류", "메일이 보낼 편지함에 멈춰 있고 전송이 안 됩니다."),
]


def simulate_outage(desk: Desk, user) -> list[int]:
    """Admin demo: three people report the same outage."""
    desk.require(user, "admin")
    staff = desk.users("employee")
    return [desk.create(staff[i % len(staff)], title, body, 2, 1, demo=True) for i, (title, body) in enumerate(OUTAGE)]


# ---- example screens: a longer past, only for `./run.sh --example` ----
PAST = {
    "network": [("VPN 접속이 자주 끊깁니다", "재택 중 10분마다 VPN이 끊깁니다."), ("3층 무선이 느립니다", "회의 중 화면 공유가 계속 멈춥니다."), ("사내망 접속이 안 됩니다", "유선으로 연결해도 사내 페이지가 안 열립니다.")],
    "security": [("의심스러운 메일을 받았습니다", "택배 안내 메일인데 주소가 이상합니다."), ("모르는 로그인 알림이 왔습니다", "새벽에 로그인 시도 알림이 왔습니다.")],
    "account": [("공유 폴더 권한 요청", "프로젝트 폴더 쓰기 권한이 필요합니다."), ("계정이 잠겼습니다", "비밀번호를 여러 번 틀려 잠겼습니다.")],
    "hardware": [("모니터 신호가 끊깁니다", "오른쪽 모니터가 가끔 꺼집니다."), ("노트북 충전이 안 됩니다", "충전기를 꽂아도 배터리가 줄어듭니다."), ("키보드 일부 키가 안 눌립니다", "스페이스 키가 잘 안 눌립니다.")],
    "software": [("엑셀이 자꾸 종료됩니다", "큰 파일을 열면 꺼집니다."), ("메신저 알림이 오지 않습니다", "업데이트 뒤 알림이 안 옵니다.")],
}
# login: tickets per category, then how many of all are P1, outages (among the P1), and rated 5
SHOWCASE = {
    "taeho": ({"network": 56, "security": 26, "account": 14, "hardware": 8}, 16, 10, 45),
    "junseo": ({"hardware": 20, "software": 4, "account": 4}, 6, 3, 14),
}
MORE_GUIDES = [
    ("network", "사내 페이지만 열리지 않을 때", ["VPN 연결 상태를 확인합니다.", "브라우저를 완전히 닫고 다시 엽니다.", "다른 사내 페이지도 안 열리는지 확인해 요청에 적습니다."]),
    ("network", "화상 회의가 자주 끊길 때", ["유선 연결로 바꿔 봅니다.", "쓰지 않는 영상과 다운로드를 멈춥니다.", "끊긴 시각과 회의실을 적어 요청합니다."]),
    ("network", "유선 연결이 안 될 때", ["케이블 양쪽을 다시 끼웁니다.", "옆자리 포트로 바꿔 봅니다.", "벽면 포트 번호를 요청에 적습니다."]),
    ("network", "새 회의실 장비를 연결할 때", ["회의실 이름과 장비 종류를 확인합니다.", "장비 뒷면의 자산 번호를 적습니다.", "연결할 날짜와 함께 요청합니다."]),
    ("network", "VPN이 느릴 때", ["큰 파일 전송을 멈춥니다.", "VPN을 끊었다가 다시 연결합니다.", "느려진 시각을 적어 요청합니다."]),
    ("security", "모르는 로그인 알림을 받았을 때", ["알림의 링크를 누르지 않습니다.", "사내 포털에서 직접 비밀번호를 바꿉니다.", "알림 시각과 함께 긴급 요청을 접수합니다."]),
    ("security", "업무용 휴대폰을 잃어버렸을 때", ["바로 긴급 요청을 접수합니다.", "마지막으로 쓴 시각과 장소를 적습니다.", "사내 계정 비밀번호를 바꿉니다."]),
    ("security", "출처를 모르는 USB를 발견했을 때", ["PC에 꽂지 않습니다.", "발견한 장소를 적습니다.", "IT지원팀에 직접 전달합니다."]),
    ("security", "첨부 파일을 실수로 열었을 때", ["PC의 네트워크를 끊습니다.", "PC를 끄지 말고 그대로 둡니다.", "다른 기기에서 긴급 요청을 접수합니다."]),
    ("account", "새 팀원의 권한을 요청할 때", ["필요한 폴더와 시스템 이름을 적습니다.", "읽기와 쓰기 중 필요한 권한을 고릅니다.", "팀장 승인 여부를 함께 적습니다."]),
]


def showcase(desk: Desk) -> None:
    """Completed work over the past months, so levels and badges can be seen.

    Only the records are made up. Levels and tiers come out of the normal rules.
    """
    store = desk.store
    if store.setting("showcase"):
        return
    real_clock, now = desk.clock, desk.now()
    staff = desk.users("employee")
    ids = {u["login"]: u["id"] for u in desk.users("tech")}
    try:
        for cat, title, steps in MORE_GUIDES:
            store.insert("guides", category=cat, title=title, steps=steps, author_id=ids["taeho"], created=iso(now - timedelta(days=40)))
        for login, (counts, urgent, outages, happy) in SHOWCASE.items():
            uid = ids[login]
            cats = [c for c, n in counts.items() for _ in range(n)]
            for i, cat in enumerate(cats):
                # P1 first, in the engineer's main field; the rest spread evenly up to three days ago.
                rank = "S" if i < urgent else "B" if i % 2 else "C"
                order = (i * 37) % len(cats)
                start = (now - timedelta(days=3 + order * 150 / len(cats))).astimezone(KST)
                start -= timedelta(days=max(0, start.weekday() - 4))  # a working day, in office hours
                start = start.replace(hour=(9, 10, 13, 14, 15, 16)[i % 6], minute=i * 7 % 50, second=0, microsecond=0)
                begun, done, closed = (start + timedelta(minutes=m) for m in (4, 25 + i % 20, 60))
                title, body = PAST[cat][i % len(PAST[cat])]
                who = staff[i % len(staff)]["id"]
                group = store.insert("incidents", title=title, category=cat, status="resolved", lead_id=uid, created=iso(start), created_by=uid,
                                     started=iso(begun), resolved=iso(done), solution="장비를 다시 시작하고 연결을 확인했습니다.") if i < outages else None
                rating = 5 if i < happy else 4
                tid = store.insert("tickets", title=title, body=body, category=cat, rank=rank, status="closed", urgency=3 if rank == "S" else 2,
                                   affected=12 if rank == "S" else 1, requester_id=who, assignee_id=uid, assigned_by="ai", created=iso(start),
                                   updated=iso(closed), due=iso(start + timedelta(hours=1)), started=iso(begun), resolved=iso(done), closed=iso(closed),
                                   solution="원인을 확인하고 조치했습니다.", rating=rating, incident_id=group)
                desk.clock = lambda at=closed: at
                desk.event(tid, who, "closed", f"만족도 {rating}/5", rating=rating, counted=1)
                desk.credit(desk.ticket(tid))
    finally:
        desk.clock = real_clock
    store.put_setting("showcase", True)
