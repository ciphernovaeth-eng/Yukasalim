#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""index.html · data.json 정합성 검사 (외부 라이브러리 없음).

    python3 verify.py

검사 항목
  1. index.html 태그 균형 / 데이터 마커 존재
  2. 내장 JSON 파싱 가능 여부 + data.json 과 항목·장소 수 일치
  3. JS 가 참조하는 모든 element id 가 HTML 에 존재
  4. 항목 필수 필드·URL 스킴 검사, 중복 id 검사, 카테고리 검사
  5. 한푼줍줍(hanpun.xyz) 잔여 0건 검사
  5-1. 커뮤니티 게시판 이름·주소(딜바다·클리앙·뽐뿌) 노출 0건 검사
  5-2. 핫딜 구매·원문 링크 검사: 쇼핑몰 원문 주소 또는 우리 쿠팡 파트너스 링크만 허용 (게시판·타인 제휴 링크 차단)
  6. 육아·생필품 핫딜 확대 기준(건수) 검사 (hotdeal_baby / hotdeal_living 분리, 육아 핫딜 최소 1건)
  6-1. 핫딜 가격 표기(원가·할인가·할인율·할인기한) 검사: 할인율↔가격 일치·할인기한 형식·확인일
       + 만료 시각(expires_at) 형식 검사 및 이미 지난 핫딜 잔여 검사
  7. 「아이와 갈만한 곳」 데이터 정합성(좌표·주소·공식 URL·지역 커버리지)
  8. 상대경로 <a href> 금지(미니앱 링크 유실 방지)
  9. 핫딜 썸네일: img/ 경로·확장자·매직바이트·5MB 이하·파일 수(80개 이하)
  10. 쿠팡 파트너스: 등록된 우리 발급 링크만 통과 · 타인 제휴/추천인 링크 차단 · 대가성 고지 표시
  11. 탭 구성 검사: '전체' 탭 없음 · 정해진 탭 순서 · 지원금 탭이 맨 마지막 · 기본 선택 탭
  12. 지원금 하위 분류(benefit_group) 검사: 5개 분류가 빈 틈 없이 나뉨 + 화면에 분류 칩이 있음
  13. 무료 체험·이벤트 수집 검사(육아·가족 이벤트 소스 살아 있음) + 마감 지난 이벤트·events_manual.json 검사
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

BASE = Path(__file__).resolve().parent
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"}
ALLOWED_CATS = ("hotdeal_baby", "hotdeal_living", "benefit", "event", "place")
HOTDEAL_CATS = ("hotdeal_baby", "hotdeal_living")
REQUIRED_REGIONS = {"seoul", "gyeonggi_south", "gyeonggi_north", "incheon",
                    "gangwon", "chungcheong", "gyeongsang", "jeolla", "jeju"}
MIN_HOTDEALS = 10      # 육아·생필품 핫딜 최소 수집 건수(총합)
MIN_LIVING = 10        # 생필품 핫딜 최소 수집 건수
# 2026-12-23: 만료일 없는 수기 고정 목록(baby_picks 14건)을 비우고 실제 진행 중인 딜만 게시하므로
# 육아 핫딜 하한을 1건으로 낮춤(0건은 오류 · 3건 미만은 경고). 생필품·전체 하한은 그대로 둡니다.
MIN_BABY = 1           # 육아 핫딜 최소 건수
KST = timezone(timedelta(hours=9))
EXPIRES_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})$")
MIN_PLACES = 40        # 아이와 갈만한 곳 최소 등록 곳수 (겨울축제가 기간 종료로 빠지면 45곳 안팎)
MIN_PLACE_PAID = 8     # 유료 명소(입장료 있는 곳) 최소 수
MIN_PLACE_FESTIVAL = 2 # 지역축제·행사 최소 수
# 공식·공공 대표 이미지가 없어 유형 아이콘으로 두는 예외.
# 2026-12-15 3차에서 뽀로로파크 금천점을 네이버 플레이스 업체 등록 대표 이미지로 채워 예외 목록을 비웠습니다.
PLACE_IMAGE_EXCEPTIONS = ()
# 2026-12-23: 아이사랑 이벤트 게시판은 참여기간이 지난 글을 본문 마감일로 거르면 0건이 되는 날이 있어,
# events_manual.json이 빈 배열이어도 오류가 나지 않도록 자동 수집 최소치를 2건으로 낮춤(2건 미만은 경고).
MIN_EVENTS = 2         # 무료 체험·이벤트 최소 수집 건수
PLACE_KINDS = ("테마파크", "아쿠아리움", "체험관", "실내놀이", "박물관", "과학관",
               "식물원", "동물원", "공원", "숲", "축제", "유적", "기타")
PLACE_TYPES = ("festival", "paid", "free", "indoor", "outdoor")
# 화면 탭 순서 — 육아 지원금·혜택은 반드시 맨 마지막
TAB_ORDER = ("hotdeal_baby", "hotdeal_living", "place", "event", "benefit")
# 지원금 하위 분류 (collect.py BENEFIT_GROUPS 와 같아야 함)
BENEFIT_GROUPS = ("현금·수당", "보육·돌봄", "의료·생활", "지자체 출산지원금", "정책·소식")
IMG_DIR = BASE / "img"
IMG_EXTS = ("jpg", "png", "webp", "gif", "svg")
IMG_MAX_FILES = 80     # img/ 파일 수 상한 (미니앱 폴더 업로드 제한)
IMG_MAX_THUMBS = 60    # 썸네일을 붙이는 핫딜 최대 건수 (이 위는 이미지 없이 카드만)
IMG_MAX_BYTES = 5 * 1024 * 1024  # 1개당 5MB
errors, warnings = [], []

# ---- 쿠팡 파트너스 규칙 (collect.py 와 같아야 함) ----
#   허용: data/coupang_links.json 에 등록된 ‘지훈님 계정’ 발급 링크만.
#   lptag 는 발급 경로에 따라 둘입니다 — 파트너스 웹 AF6033415 · Partner Open API AF8716228.
#   차단: 링크프라이스·타인 lptag·쿠팡 파트너스 어필리에이트·추천인 파라미터.
COUPANG_PARTNER_IDS = ("AF6033415", "AF8716228")
COUPANG_SHORT_RE = re.compile(r"^https://link\.coupang\.com/a/[A-Za-z0-9]+$")
COUPANG_FULL_RE = re.compile(
    r"^https://(?:www\.)?coupang\.com/[^\s]*[?&]lptag=(?:" + "|".join(COUPANG_PARTNER_IDS) + r")(?:&[^\s]*)?$"
)
COUPANG_DISCLOSURE = "※ 이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
AFFILIATE_BLOCK_SIGNS = ("linkprice", "partners.coupang.com", "coupangpartners", "utm_source=affiliate", "referral")
# 게시하면 안 되는 커뮤니티 게시판 (이름·주소·CDN 모두)
COMMUNITY_NAMES = ("딜바다", "클리앙", "뽐뿌")
COMMUNITY_DOMAINS = ("dealbada.com", "clien.net", "ppomppu.co.kr")
COMMUNITY_KEYS = ("dealbada", "clien", "ppomppu")
# 핫딜 링크로 쓰면 안 되는 호스트 (게시판·제휴 클릭 리다이렉트)
HOTDEAL_BLOCK_HOSTS = COMMUNITY_DOMAINS + (
    "linkprice.com", "link.coupang.com", "s.click.aliexpress.com", "anrdoezrs.net",
)


def sniff_ext(path: Path) -> str:
    """파일 앞부분(매직바이트)으로 실제 이미지 형식을 돌려줍니다 (아니면 '')."""
    try:
        with path.open("rb") as f:
            data = f.read(2048)
    except OSError:
        return ""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    head = data[:600].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data.lower()):
        return "svg"
    return ""


class Checker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if d.get("id"):
            self.ids.add(d["id"])
        if tag not in VOID:
            self.stack.append((tag, self.getpos()))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            errors.append(f"닫는 태그 과다: </{tag}> (line {self.getpos()[0]})")
            return
        open_tag, pos = self.stack.pop()
        if open_tag != tag:
            errors.append(f"태그 불일치: <{open_tag}> (line {pos[0]}) vs </{tag}> (line {self.getpos()[0]})")


def check_coupang(url: str) -> str:
    """우리 계정 발급 링크면 빈 문자열, 아니면 사유를 돌려줍니다."""
    u = (url or "").strip()
    if not u:
        return "빈 링크"
    if COUPANG_SHORT_RE.match(u) or COUPANG_FULL_RE.match(u):
        return ""
    return "우리 계정(lptag=AF6033415·AF8716228) 링크 형식이 아님"


def load_coupang_registry() -> tuple[set[str], set[str]]:
    """data/coupang_links.json → (등록된 발급 링크 집합, 딜 id 집합)"""
    p = BASE / "data" / "coupang_links.json"
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set(), set()
    urls, ids = set(), set()
    for link in raw.get("links") or []:
        u = str(link.get("coupang_partner_url") or "").strip()
        if u:
            urls.add(u)
            ids.add(str(link.get("deal_id") or ""))
    return urls, ids


def check_place(p: dict) -> None:
    pid = p.get("id", "")
    if not pid:
        errors.append(f"id 없는 장소: {p.get('name')}")
    if not p.get("name"):
        errors.append(f"이름 없는 장소: {pid}")
    if not p.get("address"):
        errors.append(f"주소 없는 장소: {pid}")
    if p.get("region") not in REQUIRED_REGIONS:
        errors.append(f"알 수 없는 지역 코드: {pid} -> {p.get('region')}")
    lat, lng = p.get("lat"), p.get("lng")
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        errors.append(f"좌표 누락: {pid}")
    else:
        # 한반도 대략 범위(제주 포함): 위도 33~39, 경도 124~132
        if not (33.0 <= lat <= 39.5) or not (124.0 <= lng <= 132.5):
            errors.append(f"좌표 범위 이상: {pid} -> {lat}, {lng}")
    for key, label in (("hours", "운영시간"), ("fee", "요금"), ("age", "추천 연령")):
        if not p.get(key):
            warnings.append(f"장소 {label} 비어 있음: {pid}")
    u = p.get("url") or ""
    if not u.startswith(("http://", "https://")):
        errors.append(f"장소 공식 URL 스킴 오류: {pid} -> {u[:60]}")
    if not p.get("verified_at"):
        warnings.append(f"장소 확인일 누락: {pid}")

    # ---- 유료·축제·예매 링크· 대표 이미지 (2026-12-15 확대) ----
    if p.get("kind") not in PLACE_KINDS:
        errors.append(f"장소 유형(kind)이 알 수 없음: {pid} -> {p.get('kind')}")
    for t in (p.get("types") or []):
        if t not in PLACE_TYPES:
            errors.append(f"장소 필터 키(types) 오류: {pid} -> {t}")
    if not isinstance(p.get("paid"), bool):
        errors.append(f"장소 유료 여부(paid) 누락: {pid}")
    ticket = p.get("ticket_url") or ""
    if ticket:
        if not ticket.startswith(("http://", "https://")):
            errors.append(f"예매 링크 스킴 오류: {pid} -> {ticket[:60]}")
        low = ticket.lower()
        for sign in AFFILIATE_BLOCK_SIGNS:
            if sign in low:
                errors.append(f"예매 링크에 제휴·추천인 희석: {pid} -> {sign}")
        if not p.get("ticket_provider"):
            warnings.append(f"예매 링크에 예매처 표기 누락: {pid}")
    if p.get("ticket_coupang"):
        # 쿠팡 파트너스 제휴 예매 링크 — 우리 계정 발급 링크 형식만 허용
        if not ticket or "link.coupang.com" not in ticket:
            errors.append(f"ticket_coupang 인데 쿠팡 제휴 링크 형식이 아님: {pid} -> {ticket[:60]}")
        else:
            reason = check_coupang(ticket)
            if reason:
                errors.append(f"장소 쿠팡 제휴 링크 이상: {pid} -> {reason}")
    if p.get("paid") and ticket and not p.get("price_info"):
        warnings.append(f"유료·예매 링크가 있는데 가격 안내(price_info) 없음: {pid}")
    if p.get("kind") == "축제":
        if not p.get("period_start") or not p.get("period_end"):
            errors.append(f"축제에 공식 기간이 없음: {pid}")
        else:
            for key in ("period_start", "period_end"):
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", p.get(key) or ""):
                    errors.append(f"축제 {key} 형식 오류: {pid} -> {p.get(key)}")
            if (p.get("period_end") or "") < (p.get("period_start") or ""):
                errors.append(f"축제 기간이 뒤집힘: {pid} ({p.get('period_start')} ~ {p.get('period_end')})")
            dl = p.get("days_left")
            if isinstance(dl, int) and dl < 0:
                errors.append(f"기간이 끝난 축제가 남아 있음: {pid} ({p.get('period_end')})")
    elif p.get("period_start") or p.get("period_end"):
        warnings.append(f"축제가 아닌데 기간 필드가 있음: {pid}")

    img = p.get("image") or ""
    if img:
        if not img.startswith("img/"):
            errors.append(f"장소 사진 경로가 img/ 로 시작하지 않음: {pid} -> {img[:60]}")
        elif "://" in img or ".." in img:
            errors.append(f"장소 사진 경로에 외부 URL·상위경로: {pid} -> {img[:60]}")
        else:
            path = BASE / img
            if not path.exists():
                errors.append(f"장소 사진 파일 없음: {pid} -> {img}")
            else:
                real = sniff_ext(path)
                ext = img.rsplit(".", 1)[-1].lower() if "." in img else ""
                if not real:
                    errors.append(f"장소 사진이 실제 이미지가 아님: {pid} -> {img}")
                elif real != ext and not (real == "jpg" and ext == "jpeg"):
                    errors.append(f"장소 사진 확장자·실제 형식 불일치: {pid} -> {img} (실제 {real})")
                if path.stat().st_size > IMG_MAX_BYTES:
                    errors.append(f"장소 사진 5MB 초과: {pid} -> {img}")
        if not p.get("image_credit"):
            errors.append(f"장소 사진에 출처·라이선스 표기 누락: {pid}")


def main() -> int:
    html_path = BASE / "index.html"
    data_path = BASE / "data.json"
    if not html_path.exists():
        print("index.html 없음")
        return 1
    html = html_path.read_text(encoding="utf-8")

    parser = Checker()
    parser.feed(html)
    for tag, pos in parser.stack:
        errors.append(f"닫히지 않은 태그: <{tag}> (line {pos[0]})")

    # 1) 데이터 마커
    if not re.search(r"/\*__DATA_BEGIN__\*/(.*?)/\*__DATA_END__\*/", html, re.S):
        errors.append("데이터 마커(/*__DATA_BEGIN__*/ … /*__DATA_END__*/) 없음")

    # 2) 내장 JSON
    inline = {}
    m = re.search(r'<script id="fallback-data" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        errors.append("fallback-data 스크립트 없음")
    else:
        raw = m.group(1).replace("/*__DATA_BEGIN__*/", "").replace("/*__DATA_END__*/", "")
        try:
            inline = json.loads(raw)
        except json.JSONDecodeError as e:
            errors.append(f"내장 JSON 파싱 실패: {e}")

    data = {}
    if data_path.exists():
        try:
            data = json.loads(data_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            errors.append(f"data.json 파싱 실패: {e}")

    if inline and data:
        if len(inline.get("items", [])) != len(data.get("items", [])):
            errors.append(
                f"항목 수 불일치: 내장 {len(inline.get('items', []))} vs data.json {len(data.get('items', []))}"
            )
        if len(inline.get("places", [])) != len(data.get("places", [])):
            errors.append(
                f"장소 수 불일치: 내장 {len(inline.get('places', []))} vs data.json {len(data.get('places', []))}"
            )
        if inline.get("counts") != data.get("counts"):
            warnings.append("counts 불일치(수집 후 index.html 갱신 필요)")

    # 3) element id 참조
    used = set(re.findall(r'\$\("([a-zA-Z0-9_-]+)"\)', html))
    used |= set(re.findall(r'getElementById\("([a-zA-Z0-9_-]+)"\)', html))
    used |= set(re.findall(r"getElementById\('([a-zA-Z0-9_-]+)'\)", html))
    missing = sorted(i for i in used if i not in parser.ids)
    for i in missing:
        errors.append(f"JS 가 참조하는 id 가 HTML 에 없음: #{i}")

    # 4) 항목 검사
    payload = data or inline
    items = payload.get("items", [])
    seen = set()
    for it in items:
        iid = it.get("id", "")
        if not iid:
            errors.append(f"id 없는 항목: {it.get('title')}")
        elif iid in seen:
            errors.append(f"중복 id: {iid}")
        seen.add(iid)
        if not it.get("title"):
            errors.append(f"제목 없는 항목: {iid}")
        if it.get("category") not in ALLOWED_CATS:
            errors.append(f"알 수 없는 카테고리: {iid} -> {it.get('category')}")
        for key in ("url", "apply_url"):
            u = it.get(key) or ""
            if u and not u.startswith(("http://", "https://")):
                errors.append(f"{key} 스킴 오류: {iid} -> {u[:60]}")
        if it.get("category") == "benefit" and it.get("sub") == "전국":
            if not it.get("amount") or not it.get("verified_at"):
                warnings.append(f"전국 지원금에 금액/확인일 누락: {iid}")

    # 5) 한푼줍줍 잔여 확인
    for needle in ("hanpun", "한푼줍줍", "한푼줍줍"):
        if needle in html.lower():
            errors.append(f"한푼줍줍(hanpun.xyz) 잔여 흔적: index.html 에 '{needle}'")
        if needle in json.dumps(payload, ensure_ascii=False).lower():
            errors.append(f"한푼줍줍(hanpun.xyz) 잔여 흔적: 데이터에 '{needle}'")
    for s in (payload.get("sources") or []):
        if s.get("key") == "hanpun" or "한푼" in (s.get("label") or ""):
            errors.append("수집 소스 목록에 한푼줍줍이 남아 있음")
    if "__pycache__" in html:
        warnings.append("index.html 에 불필요한 문자열(__pycache__)이 들어 있음")

    # 5-1) 커뮤니티 게시판 이름·주소 노출 금지 (2026-12-16 사용자 지시)
    data_blob_low = json.dumps(payload, ensure_ascii=False).lower()
    html_low_all = html.lower()
    for word in COMMUNITY_NAMES + COMMUNITY_DOMAINS:
        if word.lower() in html_low_all:
            errors.append(f"커뮤니티 게시판 표기가 index.html 에 남아 있음: '{word}'")
        if word.lower() in data_blob_low:
            errors.append(f"커뮤니티 게시판 표기가 데이터에 남아 있음: '{word}'")
    for s in (payload.get("sources") or []):
        if s.get("key") in COMMUNITY_KEYS or any(n in (s.get("label") or "") for n in COMMUNITY_NAMES):
            errors.append(f"수집 소스 목록에 커뮤니티 게시판이 남아 있음: {s.get('label')}")

    # 5-2) 핫딜 링크 — 쇼핑몰 원문 주소 또는 우리 쿠팡 파트너스 발급 링크만
    hotdeal_items = [i for i in items if i.get("category") in HOTDEAL_CATS]
    for it in hotdeal_items:
        iid = it.get("id", "")
        url = it.get("url") or ""
        if it.get("source_key") in COMMUNITY_KEYS:
            errors.append(f"핫딜 출처가 커뮤니티 게시판임: {iid} -> {it.get('source_key')}")
        if any(n in (it.get("source") or "") for n in COMMUNITY_NAMES):
            errors.append(f"핫딜 몰 표기가 커뮤니티 게시판임: {iid} -> {it.get('source')}")
        if not url and not it.get("coupang_partner_url"):
            errors.append(f"핫딜에 원문·구매 링크가 없음: {iid}")
        if url:
            low = url.lower()
            for host in HOTDEAL_BLOCK_HOSTS:
                if host in low:
                    errors.append(f"핫딜 링크가 게시판·제휴 리다이렉트임: {iid} -> {url[:70]}")
                    break

    # 6) 핫딜 확대 기준 (육아 / 생필품 분리)
    hotdeals = [i for i in items if i.get("category") in HOTDEAL_CATS]
    baby = [i for i in hotdeals if i.get("category") == "hotdeal_baby"]
    living = [i for i in hotdeals if i.get("category") == "hotdeal_living"]
    if len(hotdeals) < MIN_HOTDEALS:
        errors.append(f"육아·생필품 핫딜이 기준({MIN_HOTDEALS}건) 미만: {len(hotdeals)}건")
    if len(living) < MIN_LIVING:
        errors.append(f"생필품 핫딜이 기준({MIN_LIVING}건) 미만: {len(living)}건")
    if not baby:
        warnings.append("육아 핫딜(hotdeal_baby)이 0건 — 공개 게시판에 유아용품 딜이 드문 날")
    if len(baby) < MIN_BABY:
        errors.append(f"육아 핫딜이 기준({MIN_BABY}건) 미만: {len(baby)}건")
    elif len(baby) < 3:
        warnings.append(f"육아 핫딜이 적음({len(baby)}건) — 공개 게시판에 유아용품 딜이 드문 날")

    # 6-1) 핫딜 가격 표기 — 원가·할인가·할인율·할인기한은 지어내지 않고, 있는 값끼리 맞아야 합니다
    for it in hotdeals:
        iid = it.get("id", "")
        price, orig, disc = it.get("price", ""), it.get("original_price", ""), it.get("discount", "")

        def to_int(v):
            digits = re.sub(r"[^0-9]", "", str(v or ""))
            return int(digits) if digits else 0

        if disc:
            if not orig:
                errors.append(f"할인율만 있고 원가가 없음: {iid}")
            ps, os_ = to_int(price), to_int(orig)
            if ps and os_:
                if os_ <= ps:
                    errors.append(f"원가가 할인가보다 작거나 같음: {iid} ({orig} / {price})")
                else:
                    real = round((os_ - ps) / os_ * 100)
                    shown = to_int(disc)
                    if abs(real - shown) > 1:
                        errors.append(f"할인율과 가격이 맞지 않음: {iid} 표기 {disc} · 계산 {real}% ({orig} → {price})")
        if it.get("kind") == "꿀템" and disc:
            warnings.append(f"꿀템인데 할인율이 있음: {iid}")
        until = str(it.get("deal_until") or "")
        if until and until != "상시" and not re.match(r"^\d{4}-\d{2}-\d{2}", until):
            errors.append(f"할인기한 표기 형식 오류: {iid} -> {until}")
        # 만료 시각(expires_at) — ISO 8601 KST · 지난 항목이 목록에 남아 있으면 오류
        exp = str(it.get("expires_at") or "").strip()
        if exp:
            if not EXPIRES_AT_RE.match(exp):
                errors.append(f"만료 시각(expires_at) 형식 오류: {iid} -> {exp}")
            else:
                try:
                    dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=KST)
                    if dt.astimezone(KST) <= datetime.now(KST):
                        errors.append(f"만료 시각이 지난 핫딜이 남아 있음: {iid} ({exp})")
                except ValueError:
                    errors.append(f"만료 시각(expires_at) 형식 오류: {iid} -> {exp}")
    curated = [i for i in hotdeals if i.get("source_key") == "baby_picks"]
    for it in curated:
        if not it.get("deal_until"):
            errors.append(f"육아 큐레이션에 할인기한(deal_until) 누락 — '상시' 또는 날짜 필요: {it.get('id')}")
        if not it.get("checked_at"):
            errors.append(f"육아 큐레이션에 확인일(checked_at) 누락: {it.get('id')}")
    if curated and "deal-note" not in html:
        errors.append("데이터에 원가·할인율·할인기한이 있는데 index.html 에 가격 표기(.deal-note) 렌더링이 없음")
    if curated and "untilLabel" not in html:
        errors.append("index.html 에 할인기한 표기(untilLabel) 함수가 없음")
    counts = payload.get("counts") or {}
    for key, real, label in (("hotdeal_baby", len(baby), "육아"), ("hotdeal_living", len(living), "생필품")):
        if counts.get(key) != real:
            errors.append(f"counts.{key}({counts.get(key)}) 와 실제 {label} 핫딜 수({real}) 불일치")
    if counts.get("hotdeal") != len(hotdeals):
        errors.append(f"counts.hotdeal({counts.get('hotdeal')}) 와 실제 핫딜 수({len(hotdeals)}) 불일치")

    # 7) 장소 데이터
    places = payload.get("places", [])
    if len(places) < MIN_PLACES:
        errors.append(f"아이와 갈만한 곳이 기준({MIN_PLACES}곳) 미만: {len(places)}곳")
    pseen = set()
    for p in places:
        if p.get("id") in pseen:
            errors.append(f"중복 장소 id: {p.get('id')}")
        pseen.add(p.get("id"))
        check_place(p)
    covered = {p.get("region") for p in places}
    lack = sorted(REQUIRED_REGIONS - covered)
    if lack:
        errors.append("지역 커버리지 누락: " + ", ".join(lack))
    if len({p.get("city") for p in places if p.get("region") == "gyeonggi_south"}) < 5:
        warnings.append("경기 남부(용인·수원·성남 등) 장소가 5곳 미만")
    counts = payload.get("counts") or {}
    if counts.get("place") != len(places):
        errors.append(f"counts.place({counts.get('place')}) 와 실제 장소 수({len(places)}) 불일치")
    if (payload.get("place_regions") or []) and {r.get("code") for r in payload["place_regions"]} != REQUIRED_REGIONS:
        warnings.append("place_regions 목록이 표준 지역 코드와 다름")

    # 7-1) 유료 명소·지역축제·예매 링크·대표 사진 (2026-12-15 나들이 확대)
    paid_places = [p for p in places if p.get("paid")]
    if len(paid_places) < MIN_PLACE_PAID:
        errors.append(f"유료 명소가 기준({MIN_PLACE_PAID}곳) 미만: {len(paid_places)}곳")
    festivals = [p for p in places if p.get("kind") == "축제"]
    if len(festivals) < MIN_PLACE_FESTIVAL:
        warnings.append(f"지역축제·행사가 {len(festivals)}곳(기준 {MIN_PLACE_FESTIVAL}곳) — 축제 시즌이 아닐 수 있음")
    for key, real, label in (
        ("place_paid", len(paid_places), "유료 명소"),
        ("place_festival", len(festivals), "축제"),
        ("place_ticket", sum(1 for p in places if p.get("ticket_url")), "예매 링크"),
        ("place_coupang", sum(1 for p in places if p.get("ticket_coupang")), "쿠팡 제휴 예매 링크"),
        ("place_image", sum(1 for p in places if p.get("image")), "대표 사진"),
    ):
        if key in counts and counts.get(key) != real:
            errors.append(f"counts.{key}({counts.get(key)}) 와 실제 {label} 수({real}) 불일치")
    if places and "예매·최저가 보기" not in html:
        errors.append("index.html 에 예매·최저가 보기 버튼 렌더링이 없음")
    if places and any(p.get("ticket_coupang") for p in places):
        if "쿠팡 특가 예매" not in html:
            errors.append("index.html 에 쿠팡 제휴 예매 버튼 문구(쿠팡 특가 예매)가 없음")
        if "hasCoupangTicket" not in html:
            errors.append("index.html 나들이 목록의 쿠팡 대가성 고지 토글(hasCoupangTicket)이 없음")
    if places and "card-media tile" not in html:
        errors.append("index.html 에 사진 없는 장소용 아이콘 타일(.card-media.tile) 렌더링이 없음")
    if 'id="placeKindChips"' not in html:
        errors.append("장소 종류 필터 영역(#placeKindChips)이 없음")
    if "renderPlaceKindChips" not in html:
        errors.append("index.html 에 장소 종류 필터 렌더링(renderPlaceKindChips)이 없음")

    # 7-2) 장소 대표 이미지(공식 외부 URL) — 예외 목록을 뺀 모든 곳에 공식·공공 이미지가 있어야 합니다
    no_image = []
    with_url = [p for p in places if p.get("image_url")]
    for p in places:
        pid = p.get("id", "")
        u = p.get("image_url") or ""
        if not u:
            if pid in PLACE_IMAGE_EXCEPTIONS:
                warnings.append(f"공식 대표 이미지 없음(예외 목록): {pid}")
            else:
                no_image.append(pid)
            continue
        if not u.startswith(("http://", "https://")):
            errors.append(f"장소 대표 이미지(image_url) 스킴 오류: {pid} -> {u[:60]}")
        low = u.lower()
        for sign in AFFILIATE_BLOCK_SIGNS:
            if sign in low:
                errors.append(f"장소 대표 이미지에 제휴·추천인 흔석: {pid} -> {sign}")
        if not p.get("image_source"):
            errors.append(f"장소 대표 이미지에 출처(image_source) 미표기: {pid}")
    if no_image:
        errors.append("공식 대표 이미지가 없는 장소: " + ", ".join(no_image))
    if places and "image_url" not in html:
        errors.append("index.html 장소 카드가 공식 대표 이미지(image_url)를 쓰지 않음")
    if places and "image_source" not in html:
        errors.append("index.html 장소 카드가 이미지 출처(image_source)를 표시하지 않음")
    if "place_image_url" in counts and counts.get("place_image_url") != len(with_url):
        errors.append(f"counts.place_image_url({counts.get('place_image_url')}) 와 실제 공식 이미지 수({len(with_url)}) 불일치")


    # 8) 상대경로 링크 금지 (미니앱에서 링크가 사라지는 문제 방지)
    #    스크립트가 만드는 href('...' + 변수)는 정적으로 판단할 수 없으므로 제외하고,
    #    HTML에 그대로 적힌 href만 검사합니다.
    for href in re.findall(r'<a[^>]+href="([^"]*)"', html):
        h = href.strip()
        if "+" in h or h.startswith("'"):
            continue
        if h.startswith(("http://", "https://", "prompt:", "#", "mailto:", "tel:")):
            continue
        errors.append(f"상대경로 <a href> 발견(제거 필요): {h[:60]}")

    # 11) 탭 구성 — '전체' 탭 없음 · 정해진 탭 순서 · 기본 선택 탭
    if 'data-cat="all"' in html:
        errors.append("상단 카테고리에 '전체' 탭(data-cat=all)이 남아 있음")
    chip_cats = re.findall(r'<button class="chip" type="button" data-cat="([^"]+)"', html)
    if tuple(chip_cats) != TAB_ORDER:
        errors.append("탭 순서가 다름: " + " → ".join(chip_cats or ["(없음)"]) + " (기대: " + " → ".join(TAB_ORDER) + ")")
    if chip_cats and chip_cats[-1] != "benefit":
        errors.append("육아 지원금·혜택 탭이 맨 마지막이 아님: " + (chip_cats[-1] if chip_cats else ""))
    chip_pressed = re.findall(r'<button class="chip" type="button" data-cat="[^"]+" aria-pressed="(true|false)"', html)
    if chip_pressed.count("true") != 1:
        errors.append(f"기본 선택 탭이 하나가 아님(aria-pressed=true {chip_pressed.count('true')}개)")
    elif chip_pressed[0] != "true":
        errors.append("첫 탭이 기본 선택으로 표시되지 않음")
    js_tabs = re.search(r'var TABS = \[([^\]]+)\]', html)
    if not js_tabs:
        errors.append("index.html 에 탭 순서 정의(var TABS)가 없음")
    else:
        js_order = tuple(re.findall(r'"([a-z_]+)"', js_tabs.group(1)))
        if js_order != TAB_ORDER:
            errors.append("JS 탭 순서(TABS)가 HTML 탭과 다름: " + ", ".join(js_order))
    default_m = re.search(r'var state = \{ cat: "([a-z_]+)"', html)
    if not default_m:
        warnings.append("JS 기본 선택 탭(state.cat 초깃값)을 찾지 못함")
    elif default_m.group(1) != TAB_ORDER[0]:
        errors.append(f"기본 선택 탭이 첫 탭({TAB_ORDER[0]})이 아님: {default_m.group(1)}")
    for tag in re.findall(r'<button class="chip" type="button" data-cat="[^"]+"[^>]*>', html):
        if "hidden" in tag:
            errors.append("카테고리 탭이 숨김 처리되어 있음: " + tag[:80])

    # 12) 지원금 하위 분류(benefit_group)
    benefits = [i for i in items if i.get("category") == "benefit"]
    bad_group = [i.get("id") for i in benefits if i.get("benefit_group") not in BENEFIT_GROUPS]
    for iid in bad_group:
        errors.append(f"지원금 분류(benefit_group)가 없거나 알 수 없음: {iid}")
    group_counts = {g: sum(1 for i in benefits if i.get("benefit_group") == g) for g in BENEFIT_GROUPS}
    for g, n in group_counts.items():
        if n == 0:
            errors.append(f"지원금 분류 '{g}' 항목이 0건 — 분류가 고르게 나뉘지 않음")
    if counts.get("benefit_groups") != group_counts:
        errors.append(f"counts.benefit_groups 가 실제 분류 건수와 다름: {counts.get('benefit_groups')} vs {group_counts}")
    if 'id="benefitChips"' not in html:
        errors.append("지원금 분류 칩 영역(#benefitChips)이 없음")
    if "renderBenefitChips" not in html:
        errors.append("index.html 에 지원금 분류 칩 렌더링(renderBenefitChips)이 없음")
    js_groups = re.search(r'var BENEFIT_GROUPS = \[([^\]]+)\]', html)
    if not js_groups:
        errors.append("index.html 에 지원금 분류 목록(var BENEFIT_GROUPS)이 없음")
    else:
        labels = tuple(re.findall(r'"([^"]+)"', js_groups.group(1)))
        if labels != BENEFIT_GROUPS:
            errors.append("JS 지원금 분류가 데이터와 다름: " + ", ".join(labels))

    # 13) 무료 체험·이벤트 수집
    events = [i for i in items if i.get("category") == "event"]
    if len(events) < MIN_EVENTS:
        errors.append(f"무료 체험·이벤트가 기준({MIN_EVENTS}건) 미만: {len(events)}건")
    elif len(events) < 3:
        warnings.append(f"무료 체험·이벤트가 적음({len(events)}건) — 비수기에는 자동 이벤트가 적을 수 있음")
    if counts.get("event") != len(events):
        errors.append(f"counts.event({counts.get('event')}) 와 실제 이벤트 수({len(events)}) 불일치")
    event_sources = [s for s in (payload.get("sources") or []) if s.get("key") in ("childcare_event", "childcare_edu", "ddalkak", "events_manual")]
    live_sources = [s for s in event_sources if s.get("ok") and s.get("items", 0) > 0]
    if not live_sources:
        warnings.append("이벤트 소스에서 수집된 항목이 없음(사이트 구조 변경 의심)")
    now_kst = datetime.now(KST)
    for it in events:
        iid = it.get("id")
        u = it.get("url") or ""
        if not u.startswith(("http://", "https://")):
            errors.append(f"이벤트 링크 오류: {iid} -> {u[:60]}")
        low_u = u.lower()
        for host in COMMUNITY_DOMAINS:
            if host in low_u:
                errors.append(f"이벤트 링크가 커뮤니티 주소임: {iid} -> {u[:70]}")
                break
        if it.get("deadline"):
            dl = it.get("days_left")
            if isinstance(dl, int) and dl < 0:
                errors.append(f"마감 지난 이벤트가 남아 있음: {iid} ({it.get('deadline')})")
        # 만료 시각(expires_at) — 형식과 잔여 검사 (지난 이벤트가 목록에 남아 있으면 오류)
        exp = str(it.get("expires_at") or "").strip()
        if exp:
            if not EXPIRES_AT_RE.match(exp):
                errors.append(f"이벤트 만료 시각(expires_at) 형식 오류: {iid} -> {exp}")
            else:
                try:
                    dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=KST)
                    if dt.astimezone(KST) <= now_kst:
                        errors.append(f"만료 시각이 지난 이벤트가 남아 있음: {iid} ({exp})")
                except ValueError:
                    errors.append(f"이벤트 만료 시각(expires_at) 형식 오류: {iid} -> {exp}")

    # 13-1) data/events_manual.json — 수기·외부 연동 이벤트 목록 (빈 배열 []도 정상)
    manual_path = BASE / "data" / "events_manual.json"
    manual_rows = []
    if manual_path.exists():
        try:
            manual_raw = json.loads(manual_path.read_text(encoding="utf-8"))
            if isinstance(manual_raw, list):
                manual_rows = manual_raw
            elif isinstance(manual_raw, dict):
                manual_rows = manual_raw.get("events") if isinstance(manual_raw.get("events"), list) else manual_raw.get("items") or []
            else:
                errors.append("data/events_manual.json 형식 오류: 배열 또는 {\"events\": [...]} 여야 함")
        except json.JSONDecodeError as e:
            errors.append(f"data/events_manual.json 파싱 실패: {e}")
    seen_manual = set()
    for row in manual_rows:
        if not isinstance(row, dict):
            errors.append("data/events_manual.json 항목이 객체가 아님")
            continue
        rid = str(row.get("id") or "")
        if not rid:
            errors.append("data/events_manual.json 항목에 id 누락")
        elif rid in seen_manual:
            errors.append(f"data/events_manual.json 중복 id: {rid}")
        seen_manual.add(rid)
        if not str(row.get("title") or "").strip():
            errors.append(f"data/events_manual.json 제목 누락: {rid}")
        muri = str(row.get("url") or "").strip()
        if not muri.startswith(("http://", "https://")):
            errors.append(f"data/events_manual.json 원문 URL 누락/오류: {rid} -> {muri[:60]}")
        elif any(h in muri.lower() for h in COMMUNITY_DOMAINS):
            errors.append(f"data/events_manual.json 에 커뮤니티 주소: {rid} -> {muri[:70]}")
        if not str(row.get("deadline") or "").strip() and not str(row.get("expires_at") or "").strip():
            errors.append(f"data/events_manual.json 마감일(deadline/expires_at) 누락: {rid}")
        mexp = str(row.get("expires_at") or "").strip()
        if mexp:
            if not EXPIRES_AT_RE.match(mexp):
                errors.append(f"data/events_manual.json expires_at 형식 오류: {rid} -> {mexp}")
            else:
                try:
                    dt = datetime.fromisoformat(mexp.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=KST)
                    if dt.astimezone(KST) > now_kst:
                        # 파일에 미래 마감 이벤트가 있으면 실제로 이벤트 목록에 반영됐는지도 확인
                        if not any(str(i.get("title") or "") == str(row.get("title") or "") for i in events):
                            warnings.append(f"events_manual.json 항목이 이벤트 목록에 반영되지 않음: {rid}")
                except ValueError:
                    errors.append(f"data/events_manual.json expires_at 형식 오류: {rid} -> {mexp}")

    # 9-1) 핫딜 썸네일: 경로·확장자·실제 형식·용량·파일 수
    with_image = [it for it in items if it.get("image")]
    for it in with_image:
        iid = it.get("id", "")
        img = str(it["image"])
        if not img.startswith("img/"):
            errors.append(f"이미지 경로가 img/ 로 시작하지 않음: {iid} -> {img[:60]}")
            continue
        if "://" in img or ".." in img or img.startswith("img//"):
            errors.append(f"이미지 경로에 외부 URL·상위경로 사용: {iid} -> {img[:60]}")
            continue
        ext = img.rsplit(".", 1)[-1].lower() if "." in img else ""
        if ext == "jpeg":
            errors.append(f"이미지 확장자는 jpg 로 통일합니다: {iid} -> {img}")
        elif ext not in IMG_EXTS:
            errors.append(f"이미지 확장자 허용 외: {iid} -> {img}")
        path = BASE / img
        if not path.exists():
            errors.append(f"이미지 파일 없음: {iid} -> {img}")
            continue
        real = sniff_ext(path)
        if not real:
            errors.append(f"이미지 파일이 실제 이미지가 아님: {iid} -> {img}")
        elif real != ext and not (real == "jpg" and ext in ("jpg", "jpeg")):
            errors.append(f"확장자와 실제 형식 불일치: {iid} -> {img} (실제 {real})")
        size = path.stat().st_size
        if size > IMG_MAX_BYTES:
            errors.append(f"이미지 용량 5MB 초과: {iid} -> {img} ({size:,}b)")
        ext_url = it.get("image_url") or ""
        if ext_url and not ext_url.startswith(("http://", "https://")):
            errors.append(f"image_url 스킴 오류: {iid} -> {ext_url[:60]}")
    for it in items:
        if it.get("category") not in HOTDEAL_CATS and it.get("image"):
            warnings.append(f"핫딜 외 항목에 썸네일이 붙음: {it.get('id')}")

    hot_thumbs = [i for i in with_image if i.get("category") in HOTDEAL_CATS]
    if len(hot_thumbs) > IMG_MAX_THUMBS:
        warnings.append(f"썸네일 붙은 핫딜이 {IMG_MAX_THUMBS}건을 넘음: {len(hot_thumbs)}건 (collect.py 가 상위 60건만 받도록 줄입니다)")

    img_files = sorted(p for p in IMG_DIR.rglob("*") if p.is_file()) if IMG_DIR.exists() else []
    if len(img_files) > IMG_MAX_FILES:
        errors.append(f"img/ 파일이 상한({IMG_MAX_FILES}개) 초과: {len(img_files)}개 (핫딜 썸네일 + 장소 사진 합계)")
    referenced = {p.name for p in (BASE / i["image"] for i in with_image if str(i["image"]).startswith("img/"))}
    referenced |= {Path(p["image"]).name for p in places if p.get("image")}
    for f in img_files:
        if f.name not in referenced:
            warnings.append(f"목록에 없는 옛 이미지 파일: img/{f.relative_to(IMG_DIR)} (collect.py 가 정리)")
    for f in img_files:
        if f.suffix.lower().lstrip(".") not in IMG_EXTS:
            errors.append(f"img/ 에 허용 외 확장자 파일: img/{f.name}")
    if with_image and "card-media" not in html:
        errors.append("데이터에 썸네일이 있는데 index.html 에 썸네일(.card-media) 렌더링이 없음")
    data_images = (payload.get("images") or {})
    if with_image and data_images.get("with_image") != len([i for i in with_image if i.get("category") in HOTDEAL_CATS]):
        warnings.append("images 통계와 실제 썸네일 건수가 다름(수집 후 재실행 필요)")

    # 9) 보안 검사 — 제휴·추천인 차단 + 우리 쿠팡 파트너스 링크만 통과
    registry_urls, registry_ids = load_coupang_registry()
    html_low = html.lower()
    data_blob = json.dumps(payload, ensure_ascii=False)
    for needle in AFFILIATE_BLOCK_SIGNS:
        if needle in html_low or needle.lower() in data_blob.lower():
            errors.append(f"금지 패턴 발견(제휴·추천인): {needle}")
    for m in re.finditer(r"[?&]lptag=([A-Za-z0-9]+)", data_blob):
        if m.group(1) not in COUPANG_PARTNER_IDS:
            errors.append(f"다른 사람의 쿠팡 파트너스 lptag 발견: {m.group(1)}")
    # html(index.html 내장 데이터 포함)에 있는 쿠팡 링크는 모두 등록된 발급 링크여야 합니다
    html_coupang = set(re.findall(r"https://link\.coupang\.com/a/[A-Za-z0-9]+", html))
    for u in sorted(html_coupang - registry_urls):
        errors.append(f"data/coupang_links.json 에 없는 쿠팡 링크가 페이지에 있음: {u}")
    for u in sorted(registry_urls):
        if check_coupang(u):
            errors.append(f"등록된 쿠팡 링크 형식 오류: {u} — {check_coupang(u)}")
    partner_items = [i for i in items if i.get("coupang_partner_url")]
    for it in partner_items:
        u = it["coupang_partner_url"]
        reason = check_coupang(u)
        if reason:
            errors.append(f"쿠팡 파트너스 링크 이상: {it.get('id')} -> {u} ({reason})")
        if u not in registry_urls:
            errors.append(f"등록되지 않은 쿠팡 링크가 데이터에 있음: {it.get('id')} -> {u}")
        if it.get("category") not in HOTDEAL_CATS:
            errors.append(f"핫딜이 아닌 항목에 쿠팡 링크: {it.get('id')} ({it.get('category')})")
    if not partner_items:
        errors.append("쿠팡 파트너스 링크가 붙은 항목이 0건 — data/coupang_links.json 병합 실패")
    if counts.get("hotdeal_coupang") != len(partner_items):
        errors.append(f"counts.hotdeal_coupang({counts.get('hotdeal_coupang')}) 와 실제 링크 항목 수({len(partner_items)}) 불일치")
    # 대가성 고지 — 쿠팡 링크가 있으면 정해진 문구가 화면(푸터·핫딜 하단)에 보여야 합니다
    if partner_items:
        if COUPANG_DISCLOSURE not in html:
            errors.append("쿠팡 파트너스 대가성 고지 문구가 index.html 에 없음")
        if not re.search(r"coupang:\s*true", html):
            errors.append("CONFIG.coupang 이 true 가 아님 — 고지·구매 버튼이 표시되지 않음")
        if 'id="partnersNotice"' not in html:
            errors.append("핫딜 하단 대가성 고지 영역(#partnersNotice)이 없음")
        if "partnersNotice\"" not in html.replace("'", '"'):
            warnings.append("partnersNotice 토글 코드 확인 필요")
        if 'id="monetizeNotice"' not in html:
            errors.append("푸터 대가성 고지(#monetizeNotice)가 없음")
    ext_scripts = re.findall(r'<script[^>]+src="([^"]+)"', html)
    if ext_scripts:
        warnings.append("외부 스크립트: " + ", ".join(ext_scripts))
    if "googlesyndication" in html:
        errors.append("애드센스 코드가 승인 전에 삽입됨")

    # 결과
    print(f"검사 항목: html {len(html):,}b · items {len(items)}건 · places {len(places)}곳 · ids {len(parser.ids)}개")
    print("카테고리: " + ", ".join(f"{k} {v}" for k, v in (counts or {}).items()))
    print("핫딜: 총 {}건 (육아 {} · 생필품 {})".format(len(hotdeals), len(baby), len(living)))
    print("쿠팡 파트너스: 링크 {}건 · 등록 링크 {}개 · 대가성 고지 {}".format(
        len(partner_items), len(registry_urls),
        "✓" if COUPANG_DISCLOSURE in html else "✗"))
    print("탭: " + " → ".join(chip_cats or ["(없음)"]))
    print("지원금 분류: " + ", ".join(f"{g} {n}" for g, n in group_counts.items()))
    print("이벤트: {}건 · 출처 {}".format(
        len(events), ", ".join(f"{s['label']}{'✓' if s['ok'] else '✗'}({s['items']})" for s in event_sources) or "-"))
    print("이미지: 핫딜 {}건 중 {}건 썸네일 · img/ {}개 파일".format(
        len(hotdeals), len([i for i in hotdeals if i.get("image")]), len(img_files)))
    print("지역: " + ", ".join(
        f"{r.get('label', r.get('code'))} {sum(1 for p in places if p.get('region') == r.get('code'))}"
        for r in (payload.get("place_regions") or [])
    ))
    print("출처: " + ", ".join(
        f"{s['label']}{'✓' if s['ok'] else '✗'}({s['items']})" for s in (payload.get("sources") or [])
    ))
    if warnings:
        print("\n[경고]")
        for w in warnings:
            print("  -", w)
    if errors:
        print("\n[오류]")
        for e in errors:
            print("  -", e)
        return 1
    print("\n결과: 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
