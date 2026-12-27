#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
육아살림 데이터 수집기 — AI 호출 없이 파이썬 표준 라이브러리만으로 동작합니다.

    python3 collect.py                 # 수집 → data.json 저장 → index.html 내장 데이터 갱신
    python3 collect.py --no-html       # data.json 만 갱신
    python3 collect.py --check-benefits  # 지원금 출처 URL 접속 확인까지 (기본은 꺼둠)

수집 소스
  1) 육아·생필품 핫딜  핫딜 게시판(국내핫딜·이건어때·해외핫딜)의 글 제목으로 딜을 찾고, 그 글의
                     '관련링크'에 적힌 실제 쇼핑몰 원문 주소만 게시합니다(지마켓·옥션·11번가·SSG·
                     네이버쇼핑·쿠팡·카카오톡딜·토스쇼핑·롯데온·CJ온스타일·브랜드 공식몰 등).
                     게시판 이름과 게시글 주소는 게시하지 않으며, 원문 주소를 확인하지 못한 글은
                     목록에서 뺍니다. (카테고리: hotdeal_baby 육아 핫딜 / hotdeal_living 생필품 핫딜)
  2) 지원금·뉴스     아이사랑(보건복지부) 지자체 출산지원금 게시판 · 정책뉴스
     (지원금은 benefit_group 으로 현금·수당 / 보육·돌봄 / 의료·생활 / 지자체 출산지원금 / 정책·소식 분류)
  3) 무료 이벤트     아이사랑 이벤트 게시판 · 아이사랑 행사 및 교육(부모·가족 대상만)
                     · 딸깍(ddalkak.work/agent.md, 자동응모 금지 구역 제외)
  4) 아이와 갈만한 곳 data/places_seed.json (공식 안내로 확인한 장소만 수기 등록)
  5) 핫딜 썸네일      게시글 본문의 상품 사진 → img/{id}.jpg (미니앱은 외부 이미지를 못 읽음)
  6) 골드박스 딜      data/goldbox_manual.json (봇 차단으로 자동 수집 불가 — 사람이 확인한 카드만 수기 등록)
  7) 쿠팡 파트너스    data/coupang_links.json (지훈님 계정 lptag=AF6033415·AF8716228 로 발급한 링크만 딜 id 에 매칭)
  8) 쿠팡 자동 변환   파트너스 Open API(환경변수 COUPANG_ACCESS_KEY·COUPANG_SECRET_KEY) 로 쿠팡 상품 주소를
                     우리 딥링크(link.coupang.com/a/…)로 바꿔 캐시에 저장 (키가 없으면 캐시만 사용)

설계 원칙
  · 사이트 한 곳이 막히면 그 소스만 실패로 기록하고 나머지는 계속 수집합니다.
  · 확인되지 않은 지원금·금액·마감일은 절대 만들지 않습니다. 지원금 본문은
    data/benefits_seed.json(공식 출처 확인본)만 사용합니다.
  · 장소의 주소·좌표·운영시간·요금도 확인본(places_seed.json)만 씁니다.
  · 외부 자료의 제휴/추천인 코드, 강제 배너, 자동 응모 지시는 수집·게시하지 않습니다.
  · 쿠팡 파트너스 링크는 data/coupang_links.json 에 등록된 ‘지훈님 계정 발급 링크’만 씁니다.
    링크프라이스·타인 lptag·추천인 파라미터가 붙은 주소는 sanitize_url() 이 빈 값으로 버립니다.
  · 커뮤니티 게시판 이름·게시글 주소(및 그 CDN 주소)는 데이터·화면 어디에도 남기지 않습니다.
    게시되는 링크는 쇼핑몰 원문 주소와 우리 쿠팡 파트너스 발급 링크뿐입니다.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import html as htmllib
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_JSON = BASE_DIR / "data.json"
INDEX_HTML = BASE_DIR / "index.html"
BENEFITS_SEED = BASE_DIR / "data" / "benefits_seed.json"
PLACES_SEED = BASE_DIR / "data" / "places_seed.json"
COUPANG_LINKS = BASE_DIR / "data" / "coupang_links.json"    # 지훈님 쿠팡 파트너스 발급 링크 (딜 id 매칭)
GOLDBOX_MANUAL = BASE_DIR / "data" / "goldbox_manual.json"  # 골드박스 수기 등록 딜 (자동 수집 불가)
BABY_PICKS = BASE_DIR / "data" / "baby_picks.json"          # 육아 꿀템·할인 큐레이션 (쿠팡 화면에서 확인한 값만)
EVENTS_MANUAL = BASE_DIR / "data" / "events_manual.json"    # 무료 체험·이벤트 수기·외부 연동 (경품 루틴에서 찾은 공개 이벤트)

# ---- 쿠팡 파트너스 링크 규칙 ----
#   우리 계정(lptag=AF6033415)으로 발급한 주소만 게시합니다. 간편 링크(link.coupang.com/a/xxx)는
#   주소만으로 소유자를 알 수 없으므로, data/coupang_links.json 에 등록된 발급 링크와 대조해 씁니다.
COUPANG_PARTNER_ID = "AF6033415"       # 파트너스 웹에서 발급해 온 링크의 계정 lptag
COUPANG_API_PARTNER_ID = "AF8716228"   # Partner Open API(딥링크 자동 변환) 계정 lptag
# 둘 다 지훈님 본인 계정입니다 — 발급 경로가 달라 lptag 가 다를 뿐이라 검증 규칙에서 모두 허용합니다.
COUPANG_PARTNER_IDS = (COUPANG_PARTNER_ID, COUPANG_API_PARTNER_ID)
COUPANG_DISCLOSURE = (
    "※ 이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
)
COUPANG_SHORT_RE = re.compile(r"^https://link\.coupang\.com/a/[A-Za-z0-9]+$")
COUPANG_FULL_RE = re.compile(
    r"^https://(?:www\.)?coupang\.com/[^\s]*[?&]lptag=(?:" + "|".join(COUPANG_PARTNER_IDS) + r")(?:&[^\s]*)?$"
)
# 쿠팡 상품 페이지 호스트 (Open API 딥링크 변환 대상)
COUPANG_PRODUCT_HOSTS = ("www.coupang.com", "coupang.com", "m.coupang.com")
# ---- 쿠팡 파트너스 Open API 자동 딥링크 변환 ----
#   · 키는 환경변수 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 로만 읽습니다.
#     값은 코드·데이터·로그·화면 어디에도 남기지 않습니다. 키가 없으면 이 단계를 조용히 건너뜁니다.
#   · 성공한 링크는 data/coupang_links.json 캐시에 남겨 다음 실행부터 API를 다시 부르지 않습니다.
#   · 쿠팡 정책상 거부된 상품(기저귀 등)은 rejected_api 에 날짜와 함께 남기고
#     COUPANG_REJECT_RETRY_DAYS 동안은 다시 묻지 않은 채 원문 주소로 게시합니다.
COUPANG_API_HOST = "https://api-gateway.coupang.com"
COUPANG_DEEPLINK_PATH = "/v2/providers/affiliate_open_api/apis/openapi/v1/deeplink"
COUPANG_API_BATCH = 10        # 한 번에 묻는 상품 수 (API Gateway rate limit 배려)
COUPANG_API_PAUSE = 0.5       # 묶음 사이 대기(초)
COUPANG_API_TIMEOUT = 20
COUPANG_REJECT_RETRY_DAYS = 7 # API가 거부한 상품을 다시 시도하기까지
FORBIDDEN_AFFILIATE_SIGNS = ("linkprice", "partners.coupang.com", "coupangpartners", "utm_source=affiliate")

# ---- 핫딜 출처 → 쇼핑몰 원문 링크 ----
#   핫딜 게시판 글에서 딜을 찾되, 화면·데이터에는 게시판이 아니라 실제 쇼핑몰만 남깁니다.
#   글의 '관련링크'에 적힌 목적지 주소를 쇼핑몰 원문 주소로 쓰고, 게시글 주소는 저장하지 않습니다.
DEAL_FEED_KEY = "deal_feed"  # data.json 의 source_key (게시판 이름 대신 쓰는 내부 키)
FEED_POST = "https://www.dealbada.com/bbs/board.php"  # 수집만 하고 게시하지 않는 목록/상세 주소
MALL_RULES = (
    # (도메인 조각, 화면 표기) — 위에서부터 먼저 맞는 것을 씁니다
    ("coupang.com", "쿠팡"),
    ("gmarket.co.kr", "지마켓"),
    ("auction.co.kr", "옥션"),
    ("11st.co.kr", "11번가"),
    ("ssg.com", "SSG"),
    ("smartstore.naver.com", "네이버 스마트스토어"),
    ("brand.naver.com", "네이버 브랜드스토어"),
    ("shoppinglive.naver.com", "네이버 쇼핑"),
    ("shopping.naver.com", "네이버 쇼핑"),
    ("naver.me", "네이버 쇼핑"),
    ("store.kakao.com", "카카오톡딜"),
    ("lotteon.com", "롯데온"),
    ("cjonstyle.com", "CJ온스타일"),
    ("toss.shopping", "토스쇼핑"),
    ("iherb.com", "아이허브"),
    ("aliexpress", "알리익스프레스"),
    ("hmall.com", "현대H몰"),
    ("kurly.com", "컬리"),
    ("musinsa.com", "무신사"),
)
SELF_MALL_LABEL = "공식몰"  # 위 목록에 없는 브랜드 자사몰
# 게시하면 안 되는 주소 (커뮤니티 게시판·제휴 리다이렉트)
BLOCKED_PUBLISH_DOMAINS = (
    "dealbada.com", "clien.net", "ppomppu.co.kr", "linkprice.com", "partners.coupang.com",
    "coupa.ng", "link.coupang.com", "s.click.aliexpress.com",
)
# 제휴 리다이렉트가 목적지 주소를 품고 있는 호스트 — 안에 들어 있는 실제 주소를 꺼내 씁니다
EMBEDDED_LINK_HOSTS = (
    "anrdoezrs.net", "dpbolvw.net", "jdoqocy.com", "tkqlhce.com", "kqzyfj.com",
    "awin1.com", "linksynergy.com", "click.linkprice.com",
)
# 짧은 주소·리다이렉트는 목적지를 한 번 확인해 실제 쇼핑몰 주소로 바꿉니다 (못 풀면 게시하지 않음)
UNWRAP_HOSTS = (
    "naver.me", "s.click.aliexpress.com", "bit.ly", "tinyurl.com", "url.kr", "han.gl",
    "me2.do", "vo.la", "buly.kr", "coupa.ng",
)
# 추적·제휴 파라미터 — 원문 주소에서 지웁니다 (상품을 여는 데 필요한 값은 남깁니다)
TRACKING_PARAMS = (
    "lptag", "spm", "scm", "napm", "gclid", "fbclid", "referrer", "click_id", "trk",
    "trk_info", "_trkparms", "_trksid", "scid", "linkcode", "campaignid", "adgroupid",
    "creative", "source", "channel", "aff_fcid", "aff_fsk", "aff_platform", "aff_trace_key",
    "aff_short_key", "aff_sk", "tt", "sk", "sourcetype", "srcsns", "businesstype", "spreadtype",
    "terminal_id", "afsmartredirect", "gatewayadapt", "_randl_shipto",
)
# 쇼핑몰별로 상품을 여는 데 필요 없는 검색·추적 파라미터 (예: 쿠팡 상품 주소의 q·searchId·traceId)
TRACKING_PARAMS_EXTRA = {
    "coupang.com": (
        "q", "rank", "searchid", "searchrank", "itemscount", "traceid", "eventid", "eventitemid",
        "clickeventid", "koreplacement", "koresubplacement", "requestid", "source",
    ),
}
IMG_DIR = BASE_DIR / "img"  # 핫딜 썸네일 (미니앱·정적 배포에서 상대경로 img/xxx.jpg 로 읽음)

KST = timezone(timedelta(hours=9))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
TIMEOUT = 12
HOTDEAL_MAX_AGE_DAYS = 14  # 핫딜은 2주 지난 글을 내림 (가격·재고가 이미 끝난 딜)

# ---- 썸네일 규칙 (미니앱 폴더 업로드 제한에 맞춤) ----
IMG_MAX_FILES = 80           # img/ 안 파일 수 상한 (이 상한은 절대 넘기지 않음 · 하위 img/places/ 포함)
IMG_THUMB_TARGET = 60        # 썸네일을 붙일 핫딜 수 — 최신·인기순 상위 60건만 (나머지는 이미지 없이 카드)
IMG_PLACE_DIR = "img/places"  # 장소 대표 사진 (자유이용 사진만 · 핫딜 썸네일 정리 대상 아님)

# 핫딜 데이터 축소 방지 안전장치 (GitHub Actions 러너에서 딜바다가 차단되는 경우 대비)
#   새로 모은 핫딜이 이전 data.json 핫딜의 절반 미만이거나, 딜바다 수집이 실패하면
#   기존 data.json 의 핫딜·썸네일을 지우지 않고 그대로 보존합니다.
HOTDEAL_GUARD_MIN = 15        # 이보다 적게 모이면 '수집 실패'로 보고 이전 데이터 유지
HOTDEAL_GUARD_KEEP_DAYS = 21  # 보존한 이전 핫딜도 이 기간이 지나면 내림
IMG_MAX_BYTES = 5 * 1024 * 1024  # 1개당 5MB 상한
IMG_THUMB_PX = 420           # 썸네일 긴 변(px)
IMG_MIN_BYTES = 2500         # 이보다 작으면 아이콘·스페이서로 보고 버림
ALLOWED_IMG_EXT = ("jpg", "png", "webp", "gif", "svg")  # jpeg 는 jpg 로 통일
# 사이트 로고·아이콘·배너·아바타·트래킹 픽셀 — 본문 상품 이미지가 아니므로 제외
IMG_SKIP_PARTS = (
    "logo", "sprite", "banner", "avatar", "profile", "icon", "/share/", "btn_", "button",
    "blank", "spacer", "pixel", "noimage", "no_image", "dummy", "spinner", "loading",
    "1x1", "transparent", "doubleclick", "googlesyndication", "google-analytics",
    "/ads/", "adserver", "facebook.com/tr", "top.png", "prev.png", "next.png",
)

HOTDEAL_CATS = ("hotdeal_baby", "hotdeal_living")
CAT_LABEL = {
    "hotdeal_baby": "육아 핫딜",
    "hotdeal_living": "생필품 핫딜",
    "benefit": "육아 지원금·혜택",
    "event": "무료 체험·이벤트",
    "place": "아이와 갈만한 곳",
}
# 목록 정렬 순서 = 화면 탭 순서: 육아 핫딜 → 생필품 핫딜 → 아이와 갈만한 곳 → 무료 체험·이벤트 → 육아 지원금·혜택
# (지원금·혜택은 맨 마지막 후순위 탭입니다. '전체' 탭은 두지 않습니다.)
CAT_ORDER = {"hotdeal_baby": 0, "hotdeal_living": 1, "place": 2, "event": 3, "benefit": 4}

# 지원금 하위 분류 — 화면의 지원금 분류 칩과 같은 순서
BENEFIT_GROUPS = ("현금·수당", "보육·돌봄", "의료·생활", "지자체 출산지원금", "정책·소식")
BENEFIT_GROUP_LOCAL = "지자체 출산지원금"
BENEFIT_GROUP_NEWS = "정책·소식"

# ------------------------------------------------------------------ 필터 사전
# 육아용품 고유 키워드 — 이것만 있어도 육아 딜로 판단 (tier=baby)
DEAL_CORE = (
    # 위생·수유·이유식
    "기저귀", "분유", "이유식", "젖병", "젖꼭지", "쪽쪽이", "치발기", "빨대컵", "유축기",
    "떡뻥", "퓨레", "이유식기", "유아식기", "아기수저", "아기과자", "아기치즈",
    # 외출·이동
    "유모차", "카시트", "아기띠", "하이체어", "범보", "식탁의자", "기저귀가방", "유아의자",
    "아기욕조", "수면조끼", "배냇", "유아변기", "미끄럼틀", "아기침대", "범퍼침대",
    # 의류·패션
    "유아복", "아동복", "유아동", "키즈복", "아동화", "유아화", "아기옷", "아기신발",
    "키즈신발", "아기양말", "키즈양말", "아동양말", "아기내복", "내복", "상하복",
    # 케어
    "보습제", "아기로션", "아기크림", "유아크림", "수딩젤", "아기샴푸", "유아샴푸",
    "아기치약", "유아치약", "아기세제", "유아세제", "아기보습", "유아보습", "아기목욕",
    # 놀이·학습
    "장난감", "완구", "레고", "블록", "그림책", "동화책", "전집", "스티커북", "사운드북",
    "원목교구", "학습지", "학습완구", "유아놀이", "아기장난감", "아기책", "유아책",
    "아동도서", "놀이매트", "아기매트",
    # 나들이·기타
    "키즈카페", "유아풀", "워터파크",
    # 사람·상황
    "아기", "유아", "영아", "신생아", "키즈", "어린이", "아동", "베베", "육아",
    "출산", "임산부", "산모", "돌잔치", "출산선물", "아기선물",
)
# 유아 브랜드 — 브랜드명만으로 아이용품임이 분명한 경우 (tier=baby)
#   우유·요거트도 파는 유제품 회사(매일유업·파스퇴르·상하목장)는 뺐습니다 —
#   '파스퇴르 순우유맛 과자' 같은 딜이 육아 핫딜로 잘못 가기 때문입니다.
#   이 회사들의 분유·이유식 딜은 DEAL_CORE(분유·이유식·아기) 키워드로 잡힙니다.
DEAL_BRAND = (
    "하기스", "팸퍼스", "리베로", "베베스킨", "몽디에스", "궁중비책", "그린핑거",
    "아토팜", "맘앤맘", "베베쿡", "압타밀", "아이배냇", "일동후디스", "푸디버디",
    "프뢰벨", "킨도", "마더케이", "리틀클라우드", "노발락",
    "하이비", "앙블랑", "브라운", "스토케", "부가부", "잉글레시나",
    "쁘띠엘린", "세이피안", "꼬망", "베이비뵨",
)
# 생필품·살림 키워드 — 맘·주부가 집에서 사는 생활용품·식료품·위생용품 (tier=living)
#   육아용품이 아닌 살림·장보기·청소·욕실 용품을 폭넓게 넓혔습니다.
#   1자 키워드(김·차)는 ‘김포/김해’ ‘차량/주차’ 같은 오탐을 만들어서
#   조미김·구운김 / 녹차·홍차·보리차·티백처럼 구체어로만 매칭합니다.
DEAL_LIVING = (
    # 위생·세탁·청소
    "화장지", "롤휴지", "키친타올", "키친타월", "미용티슈", "물티슈", "세제", "세탁세제", "캡슐세제",
    "섬유유연제", "주방세제", "식기세척기", "락스", "곰팡이", "청소포", "막대걸레", "걸레",
    "수세미", "행주", "위생백", "지퍼백", "비닐봉투", "종량제", "쓰레기봉투", "음식물쓰레기",
    "탈취제", "제습제", "방향제", "건전지", "멀티탭", "전구", "빨래집게",
    # 식료품·장보기
    "생수", "탄산수", "우유", "멸균우유", "두유", "요거트", "요구르트", "주스", "치즈", "계란", "유정란",
    "쌀", "잡곡", "현미", "라면", "햇반", "즉석밥", "참치", "스팸", "햄", "만두", "냉동식품",
    "돈까스", "볶음밥", "치킨너겟", "어묵", "조미김", "구운김", "김치", "사과", "귤", "감귤",
    "바나나", "토마토", "고구마", "양파", "마늘", "올리브유", "식용유", "참기름",
    "간장", "고추장", "된장", "커피", "캡슐커피", "원두", "녹차", "홍차", "보리차", "티백",
    "음료", "과자", "간식", "견과류", "비타민", "유산균", "홍삼",
    # 욕실·위생
    "샴푸", "린스", "트리트먼트", "바디워시", "비누", "핸드워시", "치약", "칫솔", "가글", "크림", "로션",
    "생리대", "팬티라이너", "마스크", "손소독", "손소독제",
    # 주방·살림
    "프라이팬", "냄비", "도마", "밀폐용기", "텀블러", "수건", "타올", "이불", "침대패드", "베개",
    "매트", "가습기", "체온계", "상비약", "밴드",
)
# 성인 전용·투자·전자기기 등 육아살림과 무관한 소음 — 하나라도 있으면 그 글은 버림
DEAL_BLOCK = (
    "탈모", "코골이", "수면밴드", "다이어트", "세럼", "마스크팩", "화장품", "색소침착",
    # 성인 물티슈·마스크·생리대 같은 살림용은 살리기 위해 '성인용품'만 막습니다
    "성인용품", "콘돔", "주류", "맥주", "소주", "와인", "위스키", "담배", "전자담배", "대출",
    "보험", "주식", "코인", "그래픽카드", "rtx", "ddr", "ssd", "nvme", "모니터", "키보드",
    "마우스", "스팀", "ps5", "닌텐도", "아이패드", "아이폰", "아이돌", "노트북",
    "태블릿", "이북", "도어락", "김치냉장고", "로봇청소기", "공기청정기", "세탁기",
    "건조기", "정수기", "에어컨", "테슬라", "차량", "타이어", "캠핑", "낚시",
    "골프", "등산",
    # 살림과 무관한 IT·게임·남초 딜 (생필품 키워드 확대에 맞춰 보강)
    "스마트폰", "게임", "컴퓨터", "메인보드", "공유기", "이어폰", "헤드셋", "헤드폰",
    "스피커", "스마트워치", "보조배터리", "충전기", "usb", "드론", "액션캠", "카메라",
    "렌즈", "파워서플라이", "쿨러",
    # 가전·화장품 대형·전문 품목 (생필품 키워드에 걸려 들어오는 소음)
    "커피머신", "에스프레소 머신", "마스크시트", "앰플", "선크림", "썬크림", "파운데이션",
    "립스틱", "섀도", "네일", "향수",
)
# 문맥 없이 걸리면 오탐을 만드는 말 — 지운 뒤 키워드를 판단
#   ('김' 1글자 키워드가 김포·김해 같은 지명에 걸리는 것을 여기서 지웁니다)
DEAL_NOISE = ("아이스크림", "아이스", "아이디어", "아이콘", "가족부", "가족센터", "맘스터치",
              "김포", "김해", "김천", "김제")

# 무료 이벤트(경품·행사) 판단
EVENT_CORE = (
    "아기", "유아", "육아", "키즈", "어린이", "아동", "영아", "신생아", "출산",
    "임신", "임산부", "산모", "태교", "기저귀", "분유", "이유식", "젖병", "유모차", "카시트",
    "장난감", "그림책", "동화책", "키즈카페", "어린이집", "유치원", "보육", "양육",
    "아기띠", "베베", "프뢰벨", "킨도", "푸디버디", "놀이학교", "유아용",
    # 부모·가족 대상 행사 (공공기관 부모교육·가족프로그램까지 잡기 위해)
    "가족", "부모", "자녀", "보호자",
)
EVENT_WEAK = ("가족",)
EVENT_WEAK_CONTEXT = ("아이", "자녀", "부모", "육아", "양육", "키즈", "아기", "패밀리", "놀이", "체험")
EVENT_NOISE = (
    "아이스", "아이디어", "아이패드", "아이폰", "아이돌", "아이콘", "가족부",
    "가족플라자", "가족센터", "맘스터치", "아이스크림",
)

# 뉴스(정책) 판단
NEWS_KEYWORDS = (
    "출산", "육아", "보육", "아동", "양육", "임신", "난임", "영유아", "신생아",
    "어린이집", "유치원", "부모급여", "아동수당", "첫만남", "돌봄", "가족",
    "키즈", "아이", "학부모",
)
NEWS_NOISE = ("가족부", "가족센터", "가족플라자")

TAG_RULES = (
    ("기저귀", "기저귀"), ("분유", "분유"), ("이유식", "이유식"), ("젖병", "젖병"),
    ("유모차", "유모차"), ("카시트", "카시트"), ("장난감", "장난감"), ("레고", "완구"),
    ("그림책", "도서"), ("동화", "도서"), ("스티커북", "도서"), ("물티슈", "물티슈"),
    ("유산균", "영양제"), ("비타민", "영양제"), ("홍삼", "영양제"), ("세제", "생활"),
    ("간식", "간식"), ("과자", "간식"), ("우유", "유제품"), ("치즈", "유제품"),
    ("요거트", "유제품"), ("가습기", "계절가전"), ("체온계", "건강"), ("아기띠", "외출"),
    ("하이체어", "외출"), ("크림", "보습"), ("로션", "보습"), ("샴푸", "목욕"),
    ("치약", "구강"), ("매트", "놀이"),
    # 생필품 핫딜용 태그
    ("화장지", "생활"), ("휴지", "생활"), ("키친타올", "주방"), ("세탁세제", "세탁"),
    ("섬유유연제", "세탁"), ("주방세제", "주방"), ("락스", "청소"), ("청소포", "청소"),
    ("생수", "생수"), ("라면", "식품"), ("햇반", "식품"), ("즉석밥", "식품"),
    ("참치", "통조림"), ("스팸", "통조림"), ("만두", "냉동식품"), ("냉동", "냉동식품"),
    ("쌀", "쌀"), ("잡곡", "잡곡"), ("계란", "계란"), ("김치", "김치"), ("과일", "과일"),
    ("굴", "과일"), ("감굴", "과일"), ("바나나", "과일"), ("사과", "과일"),
    ("커피", "커피"), ("원두", "커피"), ("간장", "장류"), ("된장", "장류"), ("고추장", "장류"),
    ("참기름", "오일"), ("식용유", "오일"), ("올리브유", "오일"),
    ("핸드워시", "욕실"), ("바디워시", "욕실"), ("가글", "구강"), ("생리대", "위생"),
    ("팬티라이너", "위생"), ("기저귀", "기저귀"), ("마스크", "위생"), ("손소독", "위생"),
    ("견과류", "견과"), ("수건", "생활"), ("타올", "생활"),
)


# ------------------------------------------------------------------ 유틸
def now_kst() -> datetime:
    return datetime.now(KST)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(text or "")).strip()


def strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def parse_day(value: str, today: datetime | None = None) -> str:
    """'21:55' / '12-13' / '2026-12-14' / '2026.12.14 18:00' → 'YYYY-MM-DD' (실패 시 '')."""
    today = today or now_kst()
    v = (value or "").strip()
    if not v:
        return ""
    m = re.match(r"^(\d{1,2}):(\d{2})$", v)
    if m:
        return today.strftime("%Y-%m-%d")
    m = re.match(r"^(\d{1,2})[-./](\d{1,2})$", v)
    if m:
        return f"{today.year:04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = re.match(r"^(\d{4})[-./](\d{1,2})[-./](\d{1,2})", v)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def days_left(deadline: str, today: datetime | None = None) -> int | None:
    if not deadline:
        return None
    today = today or now_kst()
    try:
        d = datetime.strptime(deadline[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    return (d - today.date()).days


def dday_label(days: int | None) -> str:
    if days is None:
        return ""
    if days < 0:
        return "마감"
    if days == 0:
        return "오늘 마감"
    return f"D-{days}"


def parse_expires_at(value: str) -> datetime | None:
    """만료 시각(ISO 8601, 예: 2026-12-24T07:00:00+09:00) → KST aware datetime. 형식이 틀리면 None."""
    v = str(value or "").strip()
    if not v:
        return None
    try:
        if v.endswith("Z"):
            v = v[:-1] + "+00:00"
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def is_expired(value: str, now: datetime | None = None) -> bool:
    """expires_at 이 현재 시각(KST)보다 지났으면 True. 값이 없거나 형식이 틀리면 False(만료로 단정하지 않음)."""
    dt = parse_expires_at(value)
    if dt is None:
        return False
    return dt <= (now or now_kst())


# ------------------------------------------------------------------ 이벤트 마감일 추출
#   아이사랑 이벤트 게시판은 참여기간 열이 없어 제목·본문에 적힌 마감일을 읽어야 합니다.
#   '2026.12.31'·'2026-12-31'·'~ 12/31'·'~9.20.'·'12월 31일까지' 같은 표기만 마감일로 보고,
#   날짜가 없거나 알아보기 어려우면 지어내지 않고 빈 값을 돌려줍니다.
EVENT_DATE_FULL_RE = re.compile(
    r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*\.?|(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"
)
EVENT_DATE_SHORT_RE = re.compile(
    r"(?:~|∼|〜|부터)\s*(\d{1,2})\s*(?:[.\-/]\s*(\d{1,2})\s*\.?|월\s*(\d{1,2})일)"
    r"|(\d{1,2})\s*(?:[.\-/]\s*(\d{1,2})\s*\.?|월\s*(\d{1,2})일)\s*(?:까지|마감)"
    r"|(?:까지|마감)\s*[:：]?\s*(\d{1,2})\s*(?:[.\-/]\s*(\d{1,2})\s*\.?|월\s*(\d{1,2})일)"
)
EVENT_DEADLINE_CUES = ("까지", "마감", "~", "∼", "〜", "접수", "응모", "신청", "참여", "기간", "종료")


def _event_date(year: int, month: int, day: int) -> str:
    try:
        return datetime(year, month, day).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _pick_year(month: int, day: int, ref: datetime) -> str:
    """연도 없는 월·일을 기준일(ref)에 가장 가까운 해로 정합니다(연말~연초 표기 대응)."""
    candidates: list[datetime] = []
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try:
            candidates.append(datetime(y, month, day, tzinfo=KST))
        except ValueError:
            continue
    if not candidates:
        return ""
    near = [d for d in candidates if (d - ref).days >= -30]
    pool = near or candidates
    return min(pool, key=lambda d: abs((d - ref).days)).strftime("%Y-%m-%d")


def extract_event_deadline(*texts: str, posted: str = "", today: datetime | None = None) -> str:
    """제목·본문 텍스트에서 이벤트 마감일(YYYY-MM-DD)을 뽑습니다. 못 찾으면 ''."""
    today = today or now_kst()
    ref = today
    posted_day = parse_day(posted, today) if posted else ""
    if posted_day:
        try:
            ref = datetime.strptime(posted_day, "%Y-%m-%d").replace(tzinfo=KST)
        except ValueError:
            ref = today
    found: list[str] = []
    for raw in texts:
        text = norm(str(raw or ""))
        if not text:
            continue
        for m in EVENT_DATE_FULL_RE.finditer(text):
            g = m.groups()
            year, month, day = (int(g[0]), int(g[1]), int(g[2])) if g[0] else (int(g[3]), int(g[4]), int(g[5]))
            window = text[max(0, m.start() - 15):m.end() + 15]
            if not any(cue in window for cue in EVENT_DEADLINE_CUES):
                continue  # 기간·마감과 무관한 날짜(발표일·등록일 등)는 건너뜀
            day_s = _event_date(year, month, day)
            if day_s:
                found.append(day_s)
        for m in EVENT_DATE_SHORT_RE.finditer(text):
            g = m.groups()
            nums = [int(x) for x in g if x]
            if len(nums) < 2:
                continue
            month, day = nums[0], nums[1]
            day_s = _pick_year(month, day, ref)
            if day_s:
                found.append(day_s)
    if not found:
        return ""
    # 기간(시작~종료)이 여러 개면 가장 늦은 날짜를 마감일로 봅니다.
    return max(found)


def event_expires_at(deadline: str) -> str:
    """마감일 → 그날 23:59:59 KST 만료 시각(ISO 8601)."""
    if not deadline:
        return ""
    return f"{deadline[:10]}T23:59:59+09:00"


def extract_price(title: str) -> str:
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{3,})\s*원", title)
    return f"{m.group(1)}원" if m else ""


def extract_tags(text: str) -> list[str]:
    out: list[str] = []
    for key, tag in TAG_RULES:
        if key in text and tag not in out:
            out.append(tag)
    return out[:3]


def clean_noise(text: str, noise) -> str:
    out = text
    for token in noise:
        out = out.replace(token, " ")
    return out


def deal_match(title: str) -> tuple[list[str], str]:
    """육아·생필품 딜이면 (근거 키워드, tier) — tier 는 'baby' | 'living'. 아니면 ([], '').

    판정 순서: DEAL_BLOCK(살림 무관 소음) → 육아(tier=baby) → 생필품(tier=living).
    육아 판정이 먼저라 '아기 물티슈'는 육아 핫딜로 갑니다.
    """
    raw = title.lower()
    if any(b in raw for b in DEAL_BLOCK):
        return [], ""
    t = clean_noise(raw, DEAL_NOISE)
    hits = [k for k in DEAL_CORE if k in t]
    if hits:
        return hits, "baby"
    brand = [k for k in DEAL_BRAND if k in t]
    if brand:
        return brand, "baby"
    living = [k for k in DEAL_LIVING if k in t]
    if living:
        return living, "living"
    return [], ""


def deal_category(tier: str) -> str:
    """tier → 카테고리 키 ('hotdeal_baby' | 'hotdeal_living')."""
    return "hotdeal_baby" if tier == "baby" else "hotdeal_living"


def is_hotdeal(it: dict) -> bool:
    """핫딜(육아·생필품) 항목인지."""
    return it.get("category") in HOTDEAL_CATS


COMMUNITY_SOURCE_NAMES = ("딜바다", "클리앙", "뽐뿌")


def is_publishable_deal(it: dict) -> bool:
    """게시해도 되는 링크·출처만 가진 핫딜인지 (게시판 이름·게시글 주소·타인 제휴 링크는 제외)."""
    src = str(it.get("source") or "")
    if any(name in src for name in COMMUNITY_SOURCE_NAMES):
        return False
    url = str(it.get("url") or "")
    if url and (is_blocked_publish_domain(url) or is_forbidden_affiliate(url)):
        return False
    return True


def event_match(text: str) -> list[str]:
    t = clean_noise(text, EVENT_NOISE)
    hits = [k for k in EVENT_CORE if k in t]
    if hits:
        return hits
    if any(k in t for k in EVENT_WEAK) and any(k in t for k in EVENT_WEAK_CONTEXT):
        return ["가족"]
    return []


def news_match(text: str) -> bool:
    t = clean_noise(text, NEWS_NOISE)
    return any(k in t for k in NEWS_KEYWORDS)


# ------------------------------------------------------------------ HTTP
def http_get_bytes(url: str, referer: str = "", timeout: int = TIMEOUT, limit: int = IMG_MAX_BYTES) -> tuple[bytes, str]:
    """이미지 같은 바이너리를 받아 (바이트, Content-Type) 으로 돌려줍니다."""
    headers = {
        "User-Agent": UA,
        "Accept": "image/avif,image/webp,image/png,image/jpeg,image/*,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5",
        "Accept-Encoding": "identity",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        ctype = resp.headers.get("Content-Type", "") or ""
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("이미지 용량 상한 초과")
    if not data:
        raise ValueError("빈 응답")
    return data, ctype


# ------------------------------------------------------------------ 썸네일
#   미니앱은 외부 URL 이미지를 못 읽으므로 본문 이미지를 img/ 아래 로컬 파일로 내려받습니다.
#   외부 자료의 광고·배너·트래킹 픽셀은 쓰지 않고, 게시글 본문 이미지(og:image)만 씁니다.
def sniff_image(data: bytes) -> str:
    """매직바이트로 실제 이미지 형식을 판별해 확장자를 돌려줍니다 (아니면 '')."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    head = data[:600].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2000].lower()):
        return "svg"
    return ""


def is_content_image_url(url: str) -> bool:
    """게시글 본문 상품 이미지로 볼 수 있는 URL 인지 (로고·아이콘·배너·트래킹 제외)."""
    u = (url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        return False
    low = u.lower().split("?")[0].split("#")[0]
    return not any(part in low for part in IMG_SKIP_PARTS)


def abs_image_url(src: str, base_url: str) -> str:
    s = htmllib.unescape((src or "").strip())
    if not s or s.startswith("data:"):
        return ""
    if s.startswith("//"):
        return "https:" + s
    if s.startswith(("http://", "https://")):
        return s
    if s.startswith("/"):
        return urllib.parse.urljoin(base_url, s)
    return ""


def image_candidates(raw: str, base_url: str) -> list[str]:
    """상세 페이지 HTML → 본문 이미지 후보 URL (og:image 우선, 그다음 본문 첫 이미지들)."""
    cands: list[str] = []
    og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', raw, re.I) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', raw, re.I
    )
    if og:
        cands.append(abs_image_url(og.group(1), base_url))

    m = re.search(r'<div id="bo_v_con">(.*?)<!-- 본문 내용 끝', raw, re.S)
    body = m.group(1) if m else ""
    if body:
        for m in re.finditer(r'<img[^>]+src=["\']([^"\']+)["\']', body, re.I):
            u = abs_image_url(m.group(1), base_url)
            if u:
                cands.append(u)

    out: list[str] = []
    for u in cands:
        if u and u not in out and is_content_image_url(u):
            out.append(u)
    return out


def save_thumbnail(data: bytes, ext: str, item_id: str) -> str:
    """이미지를 420px 이하 썸네일로 img/{id}.jpg 로 저장하고 상대경로를 돌려줍니다.

    Pillow 가 있으면 가볍게 줄여 저장하고, 없으면(표준 라이브러리만 있는 환경)
    원본이 500KB 이하일 때만 그대로 저장합니다. 확장자는 실제 저장 형식과 맞춥니다.
    """
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image  # 선택 의존성 — 없어도 동작해야 함
    except ImportError:
        if len(data) > 500_000:
            raise ValueError("Pillow 없음 · 원본 500KB 초과")
        dest = IMG_DIR / f"{item_id}.{ext}"
        dest.write_bytes(data)
        return f"img/{dest.name}"

    import io

    dest = IMG_DIR / f"{item_id}.jpg"
    with Image.open(io.BytesIO(data)) as src:
        src.load()
        if src.width < 140 or src.height < 100:
            raise ValueError(f"너무 작은 이미지 {src.width}x{src.height}")
        if src.mode in ("RGBA", "LA", "P"):
            rgba = src.convert("RGBA")
            im = Image.new("RGB", rgba.size, (255, 255, 255))
            im.paste(rgba, mask=rgba.split()[-1])
        else:
            im = src.convert("RGB")
    im.thumbnail((IMG_THUMB_PX, IMG_THUMB_PX), Image.LANCZOS)
    im.save(dest, "JPEG", quality=82, optimize=True, progressive=True)
    if dest.stat().st_size > IMG_MAX_BYTES:
        dest.unlink()
        raise ValueError("썸네일이 5MB 초과")
    return f"img/{dest.name}"


def load_prev_payload() -> dict:
    """직전 data.json (핫딜 축소 방지 안전장치 대조용). 없으면 빈 dict."""
    if not DATA_JSON.exists():
        return {}
    try:
        return json.loads(DATA_JSON.read_text(encoding="utf-8"))
    except Exception:
        return {}


def apply_hotdeal_guard(items: list[dict], sources: list[dict], prev: dict) -> dict:
    """핫딜 수집이 무너졌을 때(소스 차단 등) 직전 data.json 의 핫딜을 지우지 않고 보존합니다.

    발동 조건 (하나라도 해당):
      · 핫딜 게시판 수집 실패 (Actions 러너에서 차단되는 경우가 있음)
      · 이번에 모은 핫딜이 0건
      · 이번 핫딜이 직전 핫딜의 절반 미만이거나 HOTDEAL_GUARD_MIN(15)건 미만
    보존한 항목도 HOTDEAL_GUARD_KEEP_DAYS(21일)가 지난 것은 내립니다.
    보존할 때도 게시할 수 없는 주소(게시판·타인 제휴 링크)를 가진 항목은 다시 넣지 않습니다.
    만료 시각(expires_at)이 지난 항목과 수기 등록(goldbox·baby_picks) 파일에서 빠진 항목도 되살리지 않습니다.
    """
    new_hot = [it for it in items if is_hotdeal(it)]
    prev_items = [it for it in (prev.get("items") or []) if is_hotdeal(it) and is_publishable_deal(it)]
    prev_count = len(prev_items)
    feed_ok = any(s.get("key") == DEAL_FEED_KEY and s.get("ok") for s in sources)
    info = {
        "triggered": False,
        "reason": "",
        "prev_hotdeal": prev_count,
        "new_hotdeal": len(new_hot),
        "preserved": 0,
        "dropped_old": 0,
        "expired_skipped": 0,
    }
    if not prev_items:
        return info
    reasons = []
    if not feed_ok:
        reasons.append("핫딜 게시판 수집 실패")
    if len(new_hot) == 0:
        reasons.append("새 핫딜 0건")
    elif len(new_hot) < max(HOTDEAL_GUARD_MIN, prev_count * 0.5):
        reasons.append(f"새 핫딜 {len(new_hot)}건 < 기준({max(HOTDEAL_GUARD_MIN, int(prev_count * 0.5))}건)")
    if not reasons:
        return info

    have = {it.get("id") for it in items}
    today = now_kst()
    cutoff = (today - timedelta(days=HOTDEAL_GUARD_KEEP_DAYS)).strftime("%Y-%m-%d")
    added = dropped = expired_skipped = 0
    for it in prev_items:
        if it.get("id") in have:
            continue
        # 수기 등록 항목은 파일에서 빠지면(만료·교체·비움) 보존으로 되살리지 않습니다
        if it.get("source_key") in ("goldbox", "baby_picks"):
            continue
        if is_expired(it.get("expires_at"), today):
            expired_skipped += 1
            continue
        posted = it.get("posted") or ""
        if posted and posted < cutoff:
            dropped += 1
            continue
        keep = dict(it)
        keep["preserved"] = True  # 화면에서 '이전 수집본' 표시
        items.append(keep)
        have.add(keep.get("id"))
        added += 1
    info.update({
        "triggered": True,
        "reason": " · ".join(reasons),
        "preserved": added,
        "dropped_old": dropped,
        "expired_skipped": expired_skipped,
    })
    return info


def count_img_files() -> int:
    """img/ 아래 전체 파일 수 (하위 img/places/ 포함) — 미니앱 폴더 80개 상한 검사용."""
    if not IMG_DIR.exists():
        return 0
    return sum(1 for p in IMG_DIR.rglob("*") if p.is_file())


def previous_images() -> dict[str, tuple[str, str]]:
    """직전 data.json 에서 이미 받아둔 썸네일 (id → (image, image_url)). 재다운로드를 줄입니다."""
    if not DATA_JSON.exists():
        return {}
    try:
        prev = json.loads(DATA_JSON.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, tuple[str, str]] = {}
    for it in prev.get("items", []):
        img = it.get("image") or ""
        if img and (BASE_DIR / img).exists():
            out[it.get("id", "")] = (img, it.get("image_url", ""))
    return out


def fetch_hotdeal_image(it: dict) -> tuple[str, str]:
    """핫딜 게시글 본문에서 상품 사진을 찾아 썸네일로 저장 → (상대경로, 원본 URL).

    원본 이미지 주소(image_url)는 게시하지 않지만, 썸네일 파일은 미리보기용으로만 남깁니다.
    """
    page = it.get("_thumb_page") or it.get("url", "")
    if not page:
        return "", ""
    try:
        raw = http_get(page)
    except Exception:
        return "", ""
    for cand in image_candidates(raw, page)[:3]:
        try:
            data, ctype = http_get_bytes(cand, referer=page)
        except Exception:
            continue
        ext = sniff_image(data)
        if ext not in ALLOWED_IMG_EXT or len(data) < IMG_MIN_BYTES:
            continue
        try:
            rel = save_thumbnail(data, ext, it["id"])
        except Exception:
            continue
        # 이미지 주소가 게시판 CDN 이면 밖으로 내보내지 않습니다 (파일만 씁니다)
        return rel, ("" if is_blocked_publish_domain(cand) else cand)
    return "", ""


def fetch_manual_image(it: dict) -> tuple[str, str]:
    """수기 등록(골드박스·육아 큐레이션) 항목의 image_url 에서 썸네일을 내려받아 img/{id}.jpg 로 저장.

    골드박스는 상품 페이지(url)가 없고 사람이 확인한 image_url만 있으므로 이 경로를 따로 둡니다.
    쿠팡 상품 이미지 호스트(thumbnail.coupangcdn.com 등)만 허용하고 제휴·게시판 주소는 쓰지 않습니다.
    """
    src = str(it.get("image_url") or "").strip()
    if not src.lower().startswith(("http://", "https://")):
        return "", ""
    if is_blocked_publish_domain(src) or is_forbidden_affiliate(src):
        return "", ""
    try:
        data, _ctype = http_get_bytes(src, referer="https://www.coupang.com/")
    except Exception:
        return "", ""
    ext = sniff_image(data)
    if ext not in ALLOWED_IMG_EXT or len(data) < IMG_MIN_BYTES:
        return "", ""
    try:
        rel = save_thumbnail(data, ext, it["id"])
    except Exception:
        return "", ""
    return rel, src


def collect_images(items: list[dict], quiet: bool = False, limit: int = IMG_THUMB_TARGET) -> dict:
    """핫딜 항목에 썸네일을 붙이고, 목록에서 빠진 옛 이미지 파일을 정리합니다.

    img/ 파일 수 상한(IMG_MAX_FILES=80)을 절대 넘기지 않도록 썸네일은 최신·인기(댓글)순
    상위 limit(기본 60)건에만 붙입니다. 나머지 핫딜은 이미지 없이 카드로만 표시됩니다.
    """
    prev = previous_images()
    hot = [it for it in items if is_hotdeal(it)]
    ranked = sorted(
        hot,
        key=lambda it: (
            it.get("posted") or "",
            int(it.get("comments") or 0),
            1 if it.get("category") == "hotdeal_baby" else 0,
        ),
        reverse=True,
    )
    targets = ranked[: max(0, min(limit, IMG_MAX_FILES))]
    reused = new = 0
    for it in targets:
        cached = prev.get(it.get("id"))
        if cached:
            it["image"], it["image_url"] = cached[0], cached[1]
            reused += 1
            continue
        # 큐레이션 시드처럼 이미 img/ 파일을 지정해 둔 항목은 다시 받지 않습니다
        if it.get("image") and (BASE_DIR / it["image"]).exists():
            reused += 1
            continue
        # 이미 내려받아 둔 같은 id 의 파일이 있으면 다시 받지 않습니다 (몰 페이지는 봇을 막는 곳이 많음)
        local = next(
            (IMG_DIR / f"{it['id']}.{ext}" for ext in ("jpg", "png", "webp", "gif") if (IMG_DIR / f"{it['id']}.{ext}").exists()
            and (IMG_DIR / f"{it['id']}.{ext}").stat().st_size > IMG_MIN_BYTES),
            None,
        )
        if local is not None:
            it["image"] = f"img/{local.name}"
            it["image_url"] = it.get("image_url") or ""
            reused += 1
            continue
        if str(it.get("image_url") or "").lower().startswith(("http://", "https://")):
            # 수기 등록 항목은 사람이 확인한 image_url 에서 직접 내려받습니다 (골드박스·큐레이션)
            rel, src = fetch_manual_image(it)
        else:
            rel, src = fetch_hotdeal_image(it)
        if rel:
            it["image"], it["image_url"] = rel, src
            new += 1
        time.sleep(0.4)  # 연속 요청으로 사이트에 부담 주지 않음

    keep = {Path(it["image"]).name for it in items if it.get("image")}
    removed = 0
    if IMG_DIR.exists():
        for f in IMG_DIR.iterdir():
            if f.is_file() and f.name not in keep:
                try:
                    f.unlink()
                    removed += 1
                except OSError:
                    pass
    stats = {
        "hotdeals_total": len(hot),
        "hotdeals": len(targets),
        "with_image": sum(1 for it in targets if it.get("image")),
        "new": new,
        "reused": reused,
        "removed": removed,
        "files": len(list(IMG_DIR.glob("*"))) if IMG_DIR.exists() else 0,
    }
    if not quiet and stats["hotdeals"]:
        cap_note = (
            f" (썸네일은 최신·인기순 상위 {IMG_THUMB_TARGET}건까지만)"
            if len(hot) > len(targets)
            else ""
        )
        print(
            f"[이미지] 핫딜 {len(hot)}건 중 {stats['with_image']}건 썸네일 "
            f"(신규 {new} · 재사용 {reused}) · 옛 파일 정리 {removed}개 · img/ {stats['files']}개{cap_note}"
        )
    return stats


def http_get(url: str, timeout: int = TIMEOUT) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml,text/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5",
            "Accept-Encoding": "identity",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        if resp.headers.get("Content-Encoding", "identity") not in ("identity", ""):
            raise ValueError(f"unsupported encoding: {resp.headers.get('Content-Encoding')}")
        return resp.read(3_000_000).decode("utf-8", "replace")


# ------------------------------------------------------------------ 소스 1: 핫딜 게시판 → 쇼핑몰 원문
def parse_feed_rows(raw: str, bo_table: str, board_label: str, today: datetime, cutoff: str) -> list[dict]:
    """목록 페이지 → 제목으로 육아·생필품 딜을 고른 행 (게시글 주소는 내부용으로만 들고 있음)."""
    rows: list[dict] = []
    for row in re.split(r"<tr class=", raw)[1:]:
        m = re.search(
            r"bo_table=" + bo_table + r"&amp;wr_id=(\d+)&page=\d+\"[^>]*>\s*"
            r"(?:<[^>]+>\s*)*([^<]{2,200}?)\s*</a>",
            row,
            re.S,
        )
        if not m:
            continue
        wr_id, title = m.group(1), norm(m.group(2))
        if not title or title.startswith("딜바다 핫딜 게시판"):
            continue
        date_cell = re.search(r'<td class="td_date">([^<]+)</td>', row)
        posted = parse_day(date_cell.group(1) if date_cell else "", today)
        if posted and posted < cutoff:
            continue
        keywords, tier = deal_match(title)
        if not keywords:
            continue
        cate = re.search(r'class="bo_cate_link">([^<]+)<', row)
        cmt = re.search(r'class="cnt_cmt">(\d+)</span>', row)
        rows.append(
            {
                "wr_id": wr_id,
                "title": title,
                "keywords": keywords,
                "tier": tier,
                "posted": posted,
                "board": norm(cate.group(1)) if cate else board_label,
                "comments": int(cmt.group(1)) if cmt else 0,
                "post_url": f"{FEED_POST}?bo_table={bo_table}&wr_id={wr_id}",
            }
        )
    return rows


def feed_item(row: dict, mall_url: str, mall: str) -> dict:
    """목록 행 + 확인된 쇼핑몰 원문 주소 → 게시할 핫딜 항목."""
    tier = row["tier"]
    board = row["board"]
    return {
        "id": f"hot-feed-{row['wr_id']}",
        "category": deal_category(tier),
        "tier": tier,
        "sub": "육아" if tier == "baby" else "생필품",
        "title": row["title"],
        "summary": "",
        "price": extract_price(row["title"]),
        "source": mall,            # 화면에는 게시판이 아니라 실제 쇼핑몰 이름을 표시합니다
        "mall": mall,
        "source_key": DEAL_FEED_KEY,
        "url": mall_url,           # 게시글 주소가 아니라 쇼핑몰 원문 주소
        "board": "" if board == "기타" else board,
        "posted": row["posted"],
        "comments": row["comments"],
        "matched": row["keywords"][:3],
        "tags": extract_tags(row["title"]),
        "_thumb_page": row["post_url"],  # 썸네일(상품 사진)만 여기서 받고 주소는 저장하지 않습니다
    }


def resolve_feed_rows(rows: list[dict], quiet: bool = False) -> tuple[list[dict], dict]:
    """게시글 상세에서 쇼핑몰 원문 주소를 확인해 항목을 만듭니다.

    원문 주소를 확인하지 못한 글(이미지·본문만 있고 관련링크가 없는 글)은 게시하지 않습니다.
    링크프라이스 같은 외부 제휴 리다이렉트는 목적지 주소만 꺼내고, 타인 제휴 파라미터는 지웁니다.
    """

    def one(row: dict) -> tuple[dict, str, str]:
        try:
            raw = http_get(row["post_url"])
        except Exception as err:
            return row, "", f"{type(err).__name__}: {err}"
        url, mall = post_mall_link(raw)
        return row, (url if mall else ""), ("" if url else "쇼핑몰 원문 링크 없음")

    items: list[dict] = []
    no_link: list[dict] = []
    errors = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for row, url, note in pool.map(one, rows):
            if url:
                items.append(feed_item(row, url, mall_label(url)))
            elif note.startswith("쇼핑몰"):
                no_link.append({"title": row["title"], "reason": note})
            else:
                errors += 1
                no_link.append({"title": row["title"], "reason": note})
    info = {"rows": len(rows), "kept": len(items), "no_link": len(no_link), "errors": errors, "skipped": no_link[:10]}
    if not quiet and no_link:
        for d in no_link[:5]:
            print(f"    · 제외: {d['title'][:40]} — {d['reason']}")
    return items, info


def scan_feed_board(bo_table: str, board_label: str, pages: int, today: datetime, cutoff: str) -> tuple[list[dict], int]:
    """게시판 한 곳의 목록을 pages 페이지까지 훑습니다 (게시판끼리 병렬, 한 게시판 안에서는 차례대로)."""
    rows: list[dict] = []
    scanned = 0
    for page in range(1, pages + 1):
        url = f"{FEED_POST}?bo_table={bo_table}&page={page}"
        try:
            raw = http_get(url)
        except Exception:
            if page == 1 and bo_table == "deal_domestic":
                raise
            break
        if "bo_table=" + bo_table not in raw:
            break
        scanned += 1
        page_newest = ""
        for row in parse_feed_rows(raw, bo_table, board_label, today, cutoff):
            if row["posted"] and row["posted"] > page_newest:
                page_newest = row["posted"]
            rows.append(row)
        if page_newest and page_newest < cutoff:
            break  # 이 페이지가 전부 기간 밖 → 다음 게시판으로
        time.sleep(0.4)  # 과도한 연속 요청 방지
    return rows, scanned


def collect_deal_feed(pages: int = 12, max_age_days: int = HOTDEAL_MAX_AGE_DAYS) -> tuple[list[dict], str]:
    """핫딜 게시판(국내핫딜·이건어때·해외핫딜)에서 육아·생필품 딜을 찾아 쇼핑몰 원문 링크로 바꿉니다.

    게시판 한 곳이 막히면 그 게시판만 비고 나머지는 계속합니다.
    한 페이지가 통째로 기간 밖이면 그 게시판은 거기서 멈춥니다(불필요한 요청을 줄입니다).
    """
    today = now_kst()
    cutoff = (today - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
    boards = (
        ("deal_domestic", "국내핫딜"),
        ("deal_domestic_minor", "이건어때"),
        ("deal_oversea", "해외핫딜"),
    )
    rows: list[dict] = []
    scanned = 0
    with ThreadPoolExecutor(max_workers=len(boards)) as pool:
        futures = {
            pool.submit(scan_feed_board, bo_table, label, pages, today, cutoff): bo_table
            for bo_table, label in boards
        }
        for future, bo_table in futures.items():
            try:
                board_rows, n = future.result()
            except Exception:
                if bo_table == "deal_domestic":
                    raise
                continue
            rows.extend(board_rows)
            scanned += n
    if not rows:
        return [], f"국내·이건어때·해외핫딜 {scanned}페이지(최근 {max_age_days}일)"
    items, info = resolve_feed_rows(rows)
    note = (
        f"국내·이건어때·해외핫딜 {scanned}페이지(최근 {max_age_days}일) · "
        f"쇼핑몰 원문 {info['kept']}건 · 원문 링크 없어 제외 {info['no_link']}건"
    )
    return items, note


# ------------------------------------------------------------------ 소스 4·5: 아이사랑 게시판
def parse_childcare_board(raw: str, today: datetime | None = None) -> list[dict]:
    today = today or now_kst()
    out: list[dict] = []
    for chunk in raw.split('onclick="jsView(')[1:]:
        seq_m = re.search(r"'(\d{4,5})',\s*'(\d{8,20})'", chunk)
        if not seq_m:
            continue
        title_m = re.search(r'return false;">\s*(?:<[^>]+>\s*)*([^<]{2,200}?)\s*</a>', chunk, re.S)
        if not title_m:
            continue
        title = norm(title_m.group(1))
        date_m = re.search(r"(\d{4}-\d{2}-\d{2})", chunk)
        summary_m = re.search(r'<div id="titleSummary\d+" class="tx_blue_s">(.*?)</div>', chunk, re.S)
        out.append(
            {
                "seq": seq_m.group(2),
                "bbs": seq_m.group(1),
                "title": title,
                "summary": norm(strip_tags(summary_m.group(1))) if summary_m else "",
                "posted": parse_day(date_m.group(1) if date_m else "", today),
            }
        )
    return out


def collect_local_benefits() -> tuple[list[dict], str]:
    raw = http_get("https://www.childcare.go.kr/?menuno=279")
    if 'jsView(' not in raw:
        raise ValueError("게시판 구조가 바뀌었거나 접속이 제한됨")
    items: list[dict] = []
    for row in parse_childcare_board(raw):
        title = row["title"]
        if "공지" in title or "업데이트 완료" in title:
            continue
        m = re.match(r"^(.*?)\s*(출산지원금|출산장려금)$", title)
        if not m:
            continue
        region = m.group(1).strip()
        items.append(
            {
                "id": f"benefit-local-{row['seq']}",
                "category": "benefit",
                "sub": "지자체",
                "benefit_group": BENEFIT_GROUP_LOCAL,
                "title": title,
                "region": region,
                "summary": row["summary"],
                "amount": "",
                "source": "아이사랑(보건복지부)",
                "source_key": "childcare",
                "url": "https://www.childcare.go.kr/?menuno=279&q_searchKey=TITLE___1002&q_searchVal="
                + urllib.parse.quote(region),
                "apply_url": "",
                "posted": row["posted"],
                "tags": ["지자체", "출산지원금"],
            }
        )
    return items, "지자체 출산지원금 게시판"


def collect_policy_news() -> tuple[list[dict], str]:
    raw = http_get("https://www.childcare.go.kr/?menuno=327")
    if 'jsView(' not in raw:
        raise ValueError("게시판 구조가 바뀌었거나 접속이 제한됨")
    items: list[dict] = []
    for row in parse_childcare_board(raw):
        title = row["title"]
        if not news_match(title + " " + row["summary"]):
            continue
        items.append(
            {
                "id": f"benefit-news-{row['seq']}",
                "category": "benefit",
                "sub": "정책·소식",
                "benefit_group": BENEFIT_GROUP_NEWS,
                "title": title,
                "summary": row["summary"],
                "amount": "",
                "source": "아이사랑 정책뉴스",
                "source_key": "childcare_news",
                "url": "https://www.childcare.go.kr/?menuno=327",
                "apply_url": "",
                "posted": row["posted"],
                "tags": ["정책", "소식"],
            }
        )
    return items, "정책뉴스"


# ------------------------------------------------------------------ 소스 6·7: 아이사랑 이벤트·행사
CHILDCARE_EVENT_BOARD = "https://www.childcare.go.kr/?menuno=299"
CHILDCARE_EDU_BOARD = "https://www.childcare.go.kr/?menuno=328"
CHILDCARE_EVENT_MAX_AGE_DAYS = 180  # 아이사랑 이벤트 보드는 참여기간을 주지 않아 등록일로 오래된 글을 내림

# 행사·교육 게시판에는 어린이집 보육교직원 대상 연수·컨설팅이 많이 섞여 있어 걸러냅니다
EDU_DROP = (
    "보육교직원", "교사", "원장", "컨설팅", "평가제", "회계", "채용", "보수교육",
    "조리", "안전교육", "아동학대", "급식", "어린이집", "유치원", "보육료", "정산",
)


def childcare_event_url(title: str) -> str:
    """아이사랑 이벤트 상세는 자바스크립트로만 열려서, 제목의 핵심 단어로 만든 검색 주소를 씨고
    검색 결과가 0건이면 게시판 주소로 돌려줍니다 (항상 열리는 링크)."""
    clean = re.sub(r"[^0-9A-Za-z가-힣 ]", " ", title)
    tokens = [t for t in clean.split() if len(t) >= 2]
    if not tokens:
        return CHILDCARE_EVENT_BOARD
    keyword = max(tokens, key=len)[:12]
    url = (
        "https://www.childcare.go.kr/?menuno=299&q_searchKey=TITLE___1002&q_searchVal="
        + urllib.parse.quote(keyword)
    )
    try:
        body = http_get(url, timeout=10)
        total = re.search(r'class="fraction"><b>총</b>\s*<span>\s*(\d+)\s*</span>', body)
        if total and int(total.group(1)) > 0:
            return url
    except Exception:
        pass
    return CHILDCARE_EVENT_BOARD


# ---- 아이사랑 이벤트 상세 → 경품 문구 ----
#   이벤트 게시판은 상세를 자바스크립트(POST)로만 열어 줍니다. jsView 와 같은 폼 값을 POST 로 보내
#   본문(<div class="content">)을 받은 뒤 '경품·상품' 줄에서 경품 이름만 뽑아 카드에 표시합니다.
#   알아볼 수 없으면 지어내지 않고 빈 값으로 두고, 화면에서는 '상세 페이지 확인'으로 표시합니다.
CHILDCARE_DETAIL_URL = "https://www.childcare.go.kr/?menuno=299"
CHILDCARE_DETAIL_FIELDS = {
    "q_currPage": "1",
    "showSummaryYn": "N",
    "listShowType": "",
    "regPwd": "",
    "iconKey": "",
    "contents": "",
    "ctgCd": "-1",
    "pageType": "VIEW",
    "toBbsCd": "",
    "newCtg": "-1",
    "delDesc": "",
    "isMove": "",
}
PRIZE_NOUN_RE = re.compile(r"(쿠폰|상품권|금액권|기프티콘|교환권|포인트|상품|선물)")
PRIZE_LABEL_RE = re.compile(
    r"(?:이벤트\s*경품|당첨\s*상품|당첨\s*선물|이벤트\s*상품|당첨상품|경품|상품)\s*[:：]?\s*(.+)$"
)
PRIZE_SKIP = (
    "확률", "당첨률", "유의", "문의", "참여 방법", "참여방법", "당첨자 발표", "당첨자발표",
    "경품은 운영", "발송",
)
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u2B00-\u2BFF]")


def http_post_form(url: str, fields: dict, timeout: int = TIMEOUT) -> str:
    """폼(POST)으로 상세 페이지를 받아 문자열로 돌려줍니다."""
    body = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": UA,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5",
            "Accept-Encoding": "identity",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read().decode("utf-8", "replace")


def html_to_text(raw: str) -> str:
    """HTML 조각을 줄 단위 텍스트로 바꿉니다."""
    text = re.sub(r"<(?:br|/p|/div|/li|/tr)\s*/?>", "\n", raw, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = htmllib.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return "\n".join(line.strip() for line in text.split("\n") if line.strip())


def tidy_prize(text: str) -> str:
    """불릿·이모지·단위 띄어쓰기를 정리합니다."""
    text = EMOJI_RE.sub(" ", text)
    text = re.sub(r"^[\s\-–—•·■□✔☑▶▷※]+(?=[가-힣A-Za-z0-9(])", "", text)
    text = re.sub(r"\s+", " ", text).strip(" ,.·-")
    text = re.sub(r"(\d[\d,]*(?:만|천|백)?)\s+(원권|원|명|분|매|개|세트)", r"\1\2", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r"\s*[xX×]\s*(?=\d)", " · ", text)
    return text.strip(" ,.·-")


def prize_noun_tail(line: str) -> str:
    """'추첨을 통해 총 200분께 시원한 ○○ 쿠폰을 드립니다' → '○○ 쿠폰'처럼 꾸밈말을 걷어냅니다."""
    words = line.split()
    cut = None
    for idx, word in enumerate(words):
        if re.search(r"(께|에게|중|및|와|과|,)$", word) or word.endswith(","):
            cut = idx
    tail = words[cut + 1:] if cut is not None else words
    while tail and re.search(r"(하고|하며|해서|한|운|은|는|던|된|인)$", tail[0]):
        tail = tail[1:]
    out = " ".join(tail)
    out = re.sub(r"\s*(?:을|를)?\s*(?:드립니다|증정합니다|증정|지급합니다|지급|받아가세요|받아 가세요).*$", "", out)
    out = re.sub(r"\s*(?:추첨|선정)\s*$", "", out)
    return out.strip(" ,.·-")


def finalize_prize(text: str) -> str:
    """추첨 인원 표기를 '(N명)' 하나로 맞춥니다."""
    text = re.sub(r"\((?:추첨\s*)?(\d[\d,]*)\s*(명|분)(?:\s*추첨)?\)", r"(\1\2)", text)
    text = re.sub(r"\s*(?:·|/|x|X|×)\s*(\d[\d,]*)\s*(명|분)\s*$", r" (\1\2)", text)
    text = re.sub(r"\)\s+(\d[\d,]*)\s*(명|분)\s*$", r") (\1\2)", text)
    return text.strip(" ,.·-")


def extract_prize(text: str) -> str:
    """상세 본문에서 경품 이름을 뽑습니다. 못 찾으면 빈 문자열."""
    lines = [tidy_prize(line) for line in text.split("\n")]
    lines = [line for line in lines if line and not any(skip in line for skip in PRIZE_SKIP)]
    for idx, line in enumerate(lines):
        m = PRIZE_LABEL_RE.search(line)
        if not m:
            continue
        rest = m.group(1).strip()
        if not rest and idx + 1 < len(lines):
            rest = lines[idx + 1]  # 라벨과 값이 다른 줄에 있는 경우
        if rest.startswith(("권", "을", "를", "들")):
            continue  # '상품권'의 '상품'처럼 낱말 중간에서 잘린 경우
        if PRIZE_NOUN_RE.search(rest) and re.search(r"\d", rest):
            return finalize_prize(rest)
    for line in lines:
        if PRIZE_NOUN_RE.search(line) and re.search(r"(원|명|분|매|개|세트)", line):
            return finalize_prize(prize_noun_tail(line))
    return ""


def prize_with_count(prize: str, text: str) -> str:
    """경품 문구에 인원이 빠져 있으면 본문의 '총 N명/분'을 붙입니다."""
    if not prize or re.search(r"\d[\d,]*\s*(?:명|분|매|개|세트)", prize):
        return prize
    m = re.search(r"([\d,]+)\s*(?:명|분)", text)
    if m and m.group(1) not in ("0",):
        return f"{prize} ({m.group(1)}명)"
    return prize


def childcare_event_body(bbs: str, seq: str) -> str:
    """아이사랑 이벤트 상세 본문을 텍스트로 가져옵니다(실패하면 빈 값)."""
    try:
        fields = dict(CHILDCARE_DETAIL_FIELDS, bbsCd=bbs, seq=seq, refSeq=seq)
        body = http_post_form(CHILDCARE_DETAIL_URL, fields)
        m = re.search(r'<div class="content">(.*?)</div>', body, re.S)
        if not m:
            return ""
        return html_to_text(m.group(1))
    except Exception:
        return ""


def childcare_event_prize(bbs: str, seq: str) -> str:
    """아이사랑 이벤트 상세에서 경품 문구를 가져옵니다(실패하면 빈 값)."""
    text = childcare_event_body(bbs, seq)
    if not text:
        return ""
    return prize_with_count(extract_prize(text), text)


def childcare_program_benefit(seq: str) -> str:
    """행사·교육 상세에서 혜택(경품·무료 참여)을 확인하고, 모르면 '상세 페이지 확인'."""
    try:
        body = http_get(
            f"https://www.childcare.go.kr/?menuno=328&flag=Sl&EDCEVENTSEQ={seq}", timeout=15
        )
        seg = body.split("board_detail", 1)[1] if "board_detail" in body else ""
        seg = seg.split("btn_gr", 1)[0]
        text = html_to_text(seg)
        prize = prize_with_count(extract_prize(text), text)
        if prize:
            return prize
        if re.search(r"참가비\s*[:：]?\s*무료|참가비\s*없|무료로?\s*(?:진행|참여|제공)", text):
            return "무료 참여"
    except Exception:
        pass
    return "상세 페이지 확인"


def collect_childcare_events() -> tuple[list[dict], str]:
    """아이사랑 '이벤트' 게시판(menuno=299) — 육아·임신 관련 참여 이벤트.

    목록은 갤러리 형태(<ul class="gallaylist">)이고, 상세는 자바스크립트로 열립니다.
    상세 주소 대신 제목 검색 주소를 쓰고, 검색이 비면 게시판 주소를 씨웁니다.
    """
    raw = http_get(CHILDCARE_EVENT_BOARD)
    if 'class="gallaylist"' not in raw:
        raise ValueError("이벤트 게시판 구조가 바뀌었거나 접속이 제한됨")
    parts = raw.split('class="gallaylist"')[1]
    entries = re.split(r'<li>\s*<a href="javascript:void\(0\);" onclick="jsView', parts)[1:]
    today = now_kst()
    cutoff = (today - timedelta(days=CHILDCARE_EVENT_MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    items: list[dict] = []
    for e in entries:
        seq_m = re.search(r"'(\d+)',\s*'(\d{8,20})'", e)
        h3 = re.search(r"<h3>(.*?)</h3>", e, re.S)
        if not seq_m or not h3:
            continue
        title = norm(re.sub(r"\s*\[\d+\]\s*$", "", strip_tags(h3.group(1))))
        if len(title) < 4:
            continue
        if any(k in title for k in ("당첨자", "당첨 발표", "명단 발표")):
            continue  # 결과 발표글은 참여할 수 있는 이벤트가 아님
        date_m = re.search(r"(\d{4}-\d{2}-\d{2})", e)
        posted = parse_day(date_m.group(1), today) if date_m else ""
        if posted and posted < cutoff:
            continue  # 오래된 글은 내림 (보드가 참여기간을 주지 않아 등록일로 판단)
        by_m = re.search(r"<li>\s*by\s*([^<]+)</li>", e)
        seq = seq_m.group(2)
        body_text = childcare_event_body(seq_m.group(1), seq)
        prize = prize_with_count(extract_prize(body_text), body_text) if body_text else ""
        # 제목·본문에 적힌 참여기간 마감일을 읽어 지난 이벤트는 내립니다(없으면 빈 값).
        deadline = extract_event_deadline(title, body_text, posted=posted, today=today)
        if deadline:
            left = days_left(deadline, today)
            if left is not None and left < 0:
                continue
        items.append(
            {
                "id": f"event-childcare-{seq}",
                "category": "event",
                "title": title,
                "summary": "아이사랑에서 진행하는 육아 참여 이벤트",
                "prize": prize or "상세 페이지 확인",
                "host": norm(by_m.group(1)) if by_m else "아이사랑",
                "source": "아이사랑 이벤트",
                "source_key": "childcare_event",
                "url": childcare_event_url(title),
                "deadline": deadline,
                "expires_at": event_expires_at(deadline),
                "posted": posted,
                "tags": ["이벤트", "아이사랑"],
            }
        )
    return items, "이벤트 게시판"


def collect_childcare_programs() -> tuple[list[dict], str]:
    """아이사랑 '행사 및 교육'(menuno=328) — 전국 육아종합지원센터의 부모·가족 행사만.

    보육교직원 대상 연수·컨설팅은 빼고, 부모·가족·아이가 참여하는 행사만 수집합니다.
    기간은 목록에 적힌 그대로(시작~종료)를 쓰고, 종료일을 마감으로 돌립니다.
    """
    raw = http_get(CHILDCARE_EDU_BOARD)
    if "fnGoDetail(" not in raw:
        raise ValueError("행사·교육 게시판 구조가 바뀌었거나 접속이 제한됨")
    rows = re.findall(
        r'<td class="divide">([^<]{0,20})</td>\s*'
        r'<td class="t_left t_con">\s*<a href="#none" onclick="fnGoDetail\((\d+)\);return false"\s*>(.*?)</a>\s*</td>.*?'
        r'<td class="divide line">\s*(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})\s*</td>',
        raw,
        re.S,
    )
    if not rows:
        raise ValueError("행사 목록을 찾지 못함")
    today = now_kst()
    items: list[dict] = []
    for region, seq, title_html, start, end in rows:
        title = norm(strip_tags(title_html))
        if not title or any(k in title for k in EDU_DROP):
            continue
        if not event_match(title):
            continue
        dl = days_left(end, today)
        if dl is not None and dl < 0:
            continue
        items.append(
            {
                "id": f"event-childcare-edu-{seq}",
                "category": "event",
                "title": title,
                "summary": f"{norm(region)} 육아종합지원센터 행사 · {start} ~ {end}",
                "prize": childcare_program_benefit(seq),
                "host": f"{norm(region)} 육아종합지원센터" if norm(region) else "육아종합지원센터",
                "region": norm(region),
                "source": "아이사랑 행사·교육",
                "source_key": "childcare_edu",
                "url": f"https://www.childcare.go.kr/?menuno=328&flag=Sl&EDCEVENTSEQ={seq}",
                "deadline": end,
                "expires_at": event_expires_at(end),
                "posted": start,
                "tags": ["행사", "부모·가족"],
            }
        )
    return items, "행사 및 교육(부모·가족)"


# ------------------------------------------------------------------ 소스 8: 딸깍
def collect_ddalkak() -> tuple[list[dict], str]:
    raw = http_get("https://ddalkak.work/agent.md")
    if "###" not in raw:
        raise ValueError("문서 형식이 바뀜")
    section_marks = [(m.start(), m.group(1).strip()) for m in re.finditer(r"^##\s+(.+?)\s*$", raw, re.M)]
    today = now_kst()
    items: list[dict] = []
    for idx, (pos, name) in enumerate(section_marks):
        if name.startswith("자동 응모 금지"):  # 사이트가 금지한 구역은 수집하지 않음
            continue
        end = section_marks[idx + 1][0] if idx + 1 < len(section_marks) else len(raw)
        body = raw[pos:end]
        hits = list(re.finditer(r"^###\s+(?:\d+\.\s*)?(.+?)\s*$", body, re.M))
        for j, m in enumerate(hits):
            start = m.end()
            stop = hits[j + 1].start() if j + 1 < len(hits) else len(body)
            chunk = body[start:stop]
            fields: dict[str, str] = {}
            for line in chunk.splitlines():
                fm = re.match(r"^-\s*([^:]+):\s*(.*)$", line.strip())
                if fm:
                    fields[fm.group(1).strip()] = fm.group(2).strip()
            head = m.group(1).strip()
            hm = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", head)
            title = hm.group(1).strip() if hm else head
            host = hm.group(2).strip() if hm else ""
            prize = fields.get("경품", "")
            if not event_match(f"{title} {prize} {host}"):
                continue
            deadline_raw = re.sub(r"\s*\(.*?\)\s*$", "", fields.get("마감", ""))
            deadline = parse_day(deadline_raw, today)
            url = fields.get("이벤트 페이지", "")
            items.append(
                {
                    "id": "event-ddalkak-" + (url.rstrip("/").split("/")[-1] if url else f"{idx}-{j}"),
                    "category": "event",
                    "title": title,
                    "summary": fields.get("조건", ""),
                    "prize": prize or "상세 페이지 확인",
                    "host": host,
                    "source": "딸깍",
                    "source_key": "ddalkak",
                    "url": url,
                    "deadline": deadline,
                    "expires_at": event_expires_at(deadline),
                    "posted": "",
                    "tags": ["딸깍"],
                    "needs_login": "로그인 불필요" not in fields.get("조건", ""),
                }
            )
    return items, "agent.md"


# ------------------------------------------------------------------ 조립
def guess_benefit_group(title: str, tags: list[str] | None = None) -> str:
    """분류(group) 값이 없는 지원금 항목을 제목·태그로 분류합니다 (확인본에 group 이 있으면 그 값을 씁니다)."""
    t = f"{title} {' '.join(tags or [])}"
    if any(k in t for k in ("보육료", "아이돌봄", "돌봄", "시간제보육")):
        return "보육·돌봄"
    if any(k in t for k in ("건강검진", "예방접종", "난임", "시술비", "의료", "검진")):
        return "의료·생활"
    return "현금·수당"


def load_seed_benefits() -> list[dict]:
    if not BENEFITS_SEED.exists():
        return []
    seed = json.loads(BENEFITS_SEED.read_text(encoding="utf-8"))
    items = []
    for e in seed.get("items", []):
        items.append(
            {
                "id": e["id"],
                "category": "benefit",
                "sub": "전국",
                "benefit_group": e.get("group") or guess_benefit_group(e["title"], e.get("tags")),
                "title": e["title"],
                "summary": e.get("note", ""),
                "amount": e.get("amount", ""),
                "target": e.get("target", ""),
                "how": e.get("how", ""),
                "source": e.get("source_name", ""),
                "source_key": "seed",
                "url": e.get("url", ""),
                "apply_url": e.get("apply_url", ""),
                "posted": "",
                "basis": e.get("basis", ""),
                "verified_at": e.get("verified_at", ""),
                "priority": e.get("priority", 99),
                "tags": e.get("tags", []),
            }
        )
    return items


def load_places() -> tuple[list[dict], list[dict], str]:
    """places_seed.json → 페이지용 장소 목록. 좌표·주소가 없는 항목은 버립니다.

    유료 명소·지역축제를 위해 kind(유형)·paid·price_info·ticket_url·period(축제 기간)·
    대표 이미지(image, image_credit)를 함께 읽습니다. 기간이 지난 축제는 내립니다.
    확인되지 않은 값은 비워 두고, 비어 있으면 화면에서도 감춥니다.
    """
    if not PLACES_SEED.exists():
        return [], [], ""
    seed = json.loads(PLACES_SEED.read_text(encoding="utf-8"))
    regions = seed.get("regions", [])
    label_of = {r["code"]: r["label"] for r in regions}
    today = now_kst()
    items: list[dict] = []
    for p in seed.get("items", []):
        if not p.get("lat") or not p.get("lng") or not p.get("address") or not p.get("name"):
            continue
        kind = p.get("kind") or guess_place_kind(p["name"], p.get("tags") or [])
        period_start = p.get("period_start") or ""
        period_end = p.get("period_end") or ""
        left = days_left(period_end, today) if period_end else None
        if left is not None and left < 0:
            continue  # 기간이 끝난 축제·행사는 목록에서 내림
        image = str(p.get("image") or "").strip()
        if image and ("://" in image or ".." in image or not (BASE_DIR / image).exists()):
            image = ""  # 파일이 없거나 외부 주소면 쓰지 않음
        # 공식 대표 이미지(외부 URL) — 웹페이지가 <img src>로 직접 불러옵니다.
        #   미니앱은 외부 이미지를 막으므로, 로컬 사진(image)이 있으면 그쪽이 우선 표시됩니다.
        image_url = sanitize_url(str(p.get("image_url") or "").strip())
        image_source = norm(str(p.get("image_source") or ""))[:90] if image_url else ""
        items.append(
            {
                "id": p["id"],
                "category": "place",
                "name": p["name"],
                "title": p["name"],
                "region": p.get("region", ""),
                "region_label": label_of.get(p.get("region", ""), p.get("region", "")),
                "city": p.get("city", ""),
                "address": p.get("address", ""),
                "lat": float(p["lat"]),
                "lng": float(p["lng"]),
                "hours": p.get("hours", ""),
                "closed": p.get("closed", ""),
                "fee": p.get("fee", ""),
                "age": p.get("age", ""),
                "indoor": bool(p.get("indoor")),
                "kind": kind,
                "paid": bool(p.get("paid")),
                "types": place_types(kind, bool(p.get("paid")), bool(p.get("indoor")), p.get("tags") or []),
                "tags": p.get("tags", []),
                "url": p.get("url", ""),
                "ticket_url": p.get("ticket_url", ""),
                "ticket_provider": p.get("ticket_provider", ""),
                # 쿠팡 파트너스 제휴 예매 링크인지 — 화면에서 '쿠팡 특가 예매' 버튼·대가성 고지 표시에 씁니다
                "ticket_coupang": is_our_coupang_link(str(p.get("ticket_url") or "")),
                "price_info": p.get("price_info", ""),
                "period_start": period_start,
                "period_end": period_end,
                "period": period_label(period_start, period_end),
                "days_left": left,
                "dday": dday_label(left) if left is not None else "",
                "note": p.get("note", ""),
                "image": image,
                "image_credit": p.get("image_credit", "") if image else "",
                "image_url": image_url,
                "image_source": image_source,
                "verified_at": p.get("verified_at", ""),
            }
        )
    return items, regions, seed.get("updated_at", "")


# ---- 장소 유형 (아이콘 틀·필터에 사용) ----
PLACE_KIND_HINTS = (
    ("축제", ("축제", "빛축제", "마켓")),
    ("아쿠아리움", ("아쿠아리움",)),
    ("테마파크", ("테마파크", "놀이공원", "놀이기구", "스노우파크")),
    ("동물원", ("동물원",)),
    ("식물원", ("식물원", "수목원", "화목원", "꽃")),
    ("유적", ("민속촌", "화성", "행궁", "궁", "전통")),
    ("과학관", ("과학관",)),
    ("박물관", ("박물관",)),
    ("숲", ("숲", "휴양림")),
    ("공원", ("공원", "산책", "수변")),
    ("체험관", ("체험", "키즈카페", "직업")),
)
PLACE_KINDS = (
    "테마파크", "아쿠아리움", "체험관", "실내놀이", "박물관", "과학관",
    "식물원", "동물원", "공원", "숲", "축제", "유적", "기타",
)


def guess_place_kind(name: str, tags: list) -> str:
    """seed 에 kind 가 없을 때 이름·태그로 유형을 정합니다 (표시용 아이콘에만 사용)."""
    text = f"{name} {' '.join(str(t) for t in tags)}"
    for label, keys in PLACE_KIND_HINTS:
        if any(k in text for k in keys):
            return label
    return "기타"


def place_types(kind: str, paid: bool, indoor: bool, tags: list) -> list[str]:
    """화면 '종류' 필터용 키 — festival / paid / indoor / free (여러 개 가능)."""
    out = []
    if kind == "축제":
        out.append("festival")
    if paid:
        out.append("paid")
    else:
        out.append("free")
    if indoor or "실내" in tags:
        out.append("indoor")
    if "야외" in tags:
        out.append("outdoor")
    return out


def period_label(start: str, end: str) -> str:
    """'2026-12-11', '2027-01-31' → '12.11~1.31' (연도가 다르면 '26.12.11~27.1.31')."""
    if not start and not end:
        return ""
    try:
        s = datetime.strptime(start[:10], "%Y-%m-%d")
        e = datetime.strptime(end[:10], "%Y-%m-%d")
    except ValueError:
        return ""
    if s.year == e.year:
        return f"{s.month}.{s.day}~{e.month}.{e.day}"
    return f"{s.year % 100}.{s.month}.{s.day}~{e.year % 100}.{e.month}.{e.day}"


def is_our_coupang_link(url: str) -> bool:
    """우리 계정으로 발급한 쿠팡 파트너스 링크 형식인지 (간편 링크 또는 lptag=AF6033415·AF8716228 URL)."""
    u = (url or "").strip()
    if not u:
        return False
    return bool(COUPANG_SHORT_RE.match(u) or COUPANG_FULL_RE.match(u))


def is_forbidden_affiliate(url: str) -> bool:
    """타인 제휴·추천인 링크인지 (링크프라이스, 다른 lptag, 쿠팡 파트너스 어필리에이트)."""
    low = (url or "").lower()
    if not low:
        return False
    if any(sign in low for sign in FORBIDDEN_AFFILIATE_SIGNS):
        return True
    m = re.search(r"[?&]lptag=([A-Za-z0-9]+)", low)
    if m and m.group(1).upper() not in COUPANG_PARTNER_IDS:
        return True  # 다른 사람의 쿠팡 파트너스 lptag
    return False


def sanitize_url(url: str) -> str:
    """게시해도 되는 주소만 남깁니다. 제휴·추천인·커뮤니티 주소는 빈 값으로 버립니다."""
    u = (url or "").strip()
    if not u or not u.startswith(("http://", "https://")):
        return ""
    if is_blocked_publish_domain(u):
        return ""
    if is_forbidden_affiliate(u):
        return ""
    return u


# ------------------------------------------------------------------ 쇼핑몰 원문 링크 추출
def url_host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def mall_label(url: str) -> str:
    """쇼핑몰 원문 주소 → 화면에 표시할 몰 이름 (모르는 브랜드몰은 '공식몰')."""
    host = url_host(url)
    for part, label in MALL_RULES:
        if part in host:
            return label
    return SELF_MALL_LABEL


def is_blocked_publish_domain(url: str) -> bool:
    """게시하면 안 되는 주소인지 (커뮤니티 게시판·제휴 리다이렉트 호스트)."""
    host = url_host(url)
    return bool(host) and any(d in host for d in BLOCKED_PUBLISH_DOMAINS)


def strip_tracking(url: str) -> str:
    """원문 주소에서 추적·제휴 파라미터를 지우고 상품을 여는 데 필요한 값만 남깁니다."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    extra = tuple(
        p for domain, params in TRACKING_PARAMS_EXTRA.items() if domain in host for p in params
    )
    keep: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        low = key.lower()
        if low in TRACKING_PARAMS or low in extra or low.startswith(("utm_", "aff_", "n_")):
            continue
        if low in seen:  # 같은 파라미터가 두 번 붙은 주소는 하나만 남깁니다
            continue
        seen.add(low)
        keep.append((key, value))
    query = urllib.parse.urlencode(keep)
    netloc = parts.netloc
    return urllib.parse.urlunsplit((parts.scheme or "https", netloc, parts.path, query, ""))


def http_location(url: str, timeout: int = 12) -> tuple[int, str, str]:
    """리다이렉트를 따라가지 않고 (상태코드, Location, 본문앞부분) 을 돌려봅니다."""

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
            return None

    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        NoRedirect,
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9",
            "Accept-Encoding": "identity",
            **({"Referer": FEED_POST} if "dealbada.com" in url else {}),
        },
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Location", "") or "", resp.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        body = ""
        try:
            body = err.read(4000).decode("utf-8", "replace")
        except Exception:
            pass
        return err.code, err.headers.get("Location", "") or "", body
    except Exception:
        return 0, "", ""


def redirect_target(location: str) -> str:
    """제휴 리다이렉트 주소의 Location 에서 실제 목적지(tu 파라미터)를 꺼냅니다."""
    loc = htmllib.unescape(location or "").strip()
    if not loc:
        return ""
    if loc.startswith("//"):
        loc = "https:" + loc
    query = urllib.parse.urlsplit(loc).query
    tu = urllib.parse.parse_qs(query).get("tu", [""])[0]
    if tu:
        return urllib.parse.unquote(tu).strip()
    if is_forbidden_affiliate(loc) or is_blocked_publish_domain(loc):
        return ""
    return loc


def resolve_short(url: str) -> str:
    """짧은 주소·광고 클릭 주소의 첫 리다이렉트 목적지를 돌려줍니다 (모르면 '').

    네이버 단축 링크는 앱 연결 페이지(app-bridge?dst=…)로 보내므로 그 안의 주소를 꺼냅니다.
    한 단계만 따라가고 나서 다시 판단합니다 (사이트가 쿠키를 심으려고 여러 번 도는 경우가 있음).
    """
    code, location, body = http_location(url)
    if not (300 <= code < 400) or not location:
        return ""
    nxt = urllib.parse.urljoin(url, location)
    dst = urllib.parse.parse_qs(urllib.parse.urlsplit(nxt).query).get("dst", [""])[0]
    if dst:
        text = urllib.parse.unquote(dst)
        m = re.search(r"[?&]url=([^&]+)", text)
        if m:
            return urllib.parse.unquote(m.group(1)).strip()
        return text.strip() if text.startswith(("http://", "https://")) else ""
    return nxt


def embedded_target(url: str) -> str:
    """제휴 리다이렉트 주소 안에 들어 있는 실제 쇼핑몰 주소를 꺼냅니다."""
    hits = [m.start() for m in re.finditer(r"https?://", url)]
    if len(hits) < 2:
        return ""
    return url[hits[-1]:]


def normalize_mall_url(url: str, depth: int = 0) -> tuple[str, str]:
    """게시글이 가리키는 주소 → (게시할 쇼핑몰 원문 주소, 몰 이름). 못 쓰는 주소는 ('', '')."""
    u = htmllib.unescape((url or "").strip())
    if u.startswith("//"):
        u = "https:" + u
    if not u.startswith(("http://", "https://")):
        return "", ""
    host = url_host(u)
    if not host:
        return "", ""
    if depth < 2:
        # 제휴 리다이렉트가 주소를 품고 있으면 그 주소로 바꿔서 다시 판단합니다
        if "linkprice.com" in host:
            tu = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query).get("tu", [""])[0]
            return normalize_mall_url(urllib.parse.unquote(tu), depth + 1) if tu else ("", "")
        if any(h in host for h in EMBEDDED_LINK_HOSTS):
            inner = embedded_target(u)
            if inner:
                return normalize_mall_url(inner, depth + 1)
            return "", ""
        # 짧은 주소는 목적지를 한 번만 확인해 쇼핑몰 주소로 바꿉니다
        if any(host == h or host.endswith("." + h) for h in UNWRAP_HOSTS):
            target = resolve_short(u)
            if not target:
                return "", ""
            return normalize_mall_url(target, depth + 1)
    clean = strip_tracking(u)
    if is_blocked_publish_domain(clean) or is_forbidden_affiliate(clean):
        return "", ""
    if "%" in clean or "…" in clean:  # 잘린 주소·이중 인코딩은 그대로 쓰지 않습니다
        return "", ""
    return clean, mall_label(clean)


def post_related_links(raw: str, limit: int = 2) -> list[str]:
    """게시글 상세의 '관련링크' 중 첫 limit 개 (글쓴이가 적은 목적지 링크).

    표시 문구(<strong>)는 긴 주소를 '…'로 잘라 놓기 때문에 쓰지 않고,
    링크 주소(link.php)를 씨서 실제 목적지를 확인합니다.
    """
    out: list[str] = []
    i = raw.find('id="bo_v_link"')
    if i < 0:
        return out
    seg = raw[i:i + 12000]
    for li in re.split(r"<li>", seg)[1:]:
        m = re.search(r'<a href="([^"]+)"', li)
        if not m:
            continue
        href = htmllib.unescape(m.group(1)).strip()
        if href.startswith("//"):
            href = "https:" + href
        if href.startswith(("http://", "https://")) and href not in out:
            out.append(href)
        if len(out) >= limit:
            break
    return out


def post_mall_link(raw: str) -> tuple[str, str]:
    """게시글 상세 → (쇼핑몰 원문 주소, 몰 이름). 확인이 안 되면 ('', '')."""
    for link in post_related_links(raw):
        code, location, body = http_location(link)
        target = redirect_target(location)
        if not target and body:
            m = re.search(r"[?&]tu=([^&\"']+)", body)
            if m:
                target = urllib.parse.unquote(m.group(1))
        if not target:
            continue
        url, mall = normalize_mall_url(target)
        if url:
            return url, mall
    return "", ""


def load_coupang_links() -> tuple[dict[str, dict], str]:
    """data/coupang_links.json → {deal_id: {coupang_partner_url, ...}}. 형식이 우리 링크가 아니면 버립니다."""
    try:
        raw = json.loads(COUPANG_LINKS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, "data/coupang_links.json 없음"
    except (json.JSONDecodeError, OSError) as err:
        return {}, f"data/coupang_links.json 읽기 실패: {err}"
    out: dict[str, dict] = {}
    skipped = 0
    for link in raw.get("links") or []:
        deal_id = str(link.get("deal_id") or "").strip()
        url = str(link.get("coupang_partner_url") or "").strip()
        if not deal_id or not url or is_forbidden_affiliate(url) or not is_our_coupang_link(url):
            skipped += 1
            continue
        out[deal_id] = link
    note = f"{len(out)}건" + (f" (형식 불일치 {skipped}건 제외)" if skipped else "")
    return out, note


def load_coupang_cache() -> dict:
    """data/coupang_links.json 전체 (links · rejected_api 등을 그대로). 없거나 깨지면 빈 틀."""
    try:
        raw = json.loads(COUPANG_LINKS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"links": [], "rejected_api": []}
    except (json.JSONDecodeError, OSError):
        return {"links": [], "rejected_api": []}
    if not isinstance(raw, dict):
        return {"links": [], "rejected_api": []}
    if not isinstance(raw.get("links"), list):
        raw["links"] = []
    if not isinstance(raw.get("rejected_api"), list):
        raw["rejected_api"] = []
    return raw


def save_coupang_cache(cache: dict) -> None:
    """data/coupang_links.json 을 원자적으로 저장 (임시 파일 → 교체)."""
    tmp = COUPANG_LINKS.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(COUPANG_LINKS)


def coupang_api_keys() -> tuple[str, str]:
    """Open API 키를 환경변수에서만 읽습니다. 값은 어떤 경우에도 출력하지 않습니다."""
    access = (os.environ.get("COUPANG_ACCESS_KEY") or "").strip()
    secret = (os.environ.get("COUPANG_SECRET_KEY") or "").strip()
    return access, secret


def coupang_authorization(access_key: str, secret_key: str, method: str, path: str, query: str = "") -> str:
    """쿠팡 파트너스 Open API 서명 헤더 (HMAC-SHA256 · GMT 기준 YYMMDDTHHMMSSZ)."""
    signed_date = datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    message = signed_date + method + path + query
    signature = hmac.new(secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"CEA algorithm=HmacSHA256, access-key={access_key}, "
        f"signed-date={signed_date}, signature={signature}"
    )


def coupang_deeplink_batch(urls: list[str], access_key: str, secret_key: str) -> dict[str, str]:
    """상품 주소 묶음 → {원문 주소: https://link.coupang.com/a/…}.

    쿠팡이 거부한 주소는 shortenUrl 없이 돌아오므로 결과에서 빠집니다.
    묶음 응답 자체가 실패(rCode≠0)하면 ValueError — 부르는 쪽이 낱개 재시도로 넘어갑니다.
    """
    payload = json.dumps({"coupangUrls": list(urls)}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(COUPANG_API_HOST + COUPANG_DEEPLINK_PATH, data=payload, method="POST")
    req.add_header("Authorization", coupang_authorization(access_key, secret_key, "POST", COUPANG_DEEPLINK_PATH))
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", UA)
    with urllib.request.urlopen(req, timeout=COUPANG_API_TIMEOUT, context=ssl.create_default_context()) as resp:
        raw = resp.read(1_000_000).decode("utf-8", "replace")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError("응답을 해석하지 못함")
    code = str(body.get("rCode") or "")
    if code != "0":
        raise ValueError(f"rCode {code} · {str(body.get('rMessage') or '')[:60]}")
    out: dict[str, str] = {}
    for row in body.get("data") or []:
        original = str(row.get("originalUrl") or "").strip()
        short = str(row.get("shortenUrl") or "").strip()
        if original and short and COUPANG_SHORT_RE.match(short) and not is_forbidden_affiliate(short):
            out[original] = short
    return out


def coupang_convert_chunk(chunk: list[str], access_key: str, secret_key: str) -> tuple[dict[str, str], dict[str, str], str]:
    """주소 묶음 하나 변환 → ({원문: 단축}, {원문: 거부 사유}, 오류 메시지).

    묶음에 거부 상품만 있으면 API 가 묶음 전체를 rCode≠0 으로 돌려주므로,
    그때는 낱개로 나눠 어느 주소가 거부된 것인지 가립니다(네트워크·인증 오류와 구분).
    """
    out: dict[str, str] = {}
    rejected: dict[str, str] = {}
    try:
        out = coupang_deeplink_batch(chunk, access_key, secret_key)
    except ValueError as err:
        if len(chunk) == 1:
            return {}, {chunk[0]: str(err)[:60]}, ""
        for one in chunk:
            try:
                out.update(coupang_deeplink_batch([one], access_key, secret_key))
            except ValueError as one_err:
                rejected[one] = str(one_err)[:60]
            except Exception as one_err:  # 네트워크·인증 오류 — 거부로 기록하지 않음
                return out, rejected, f"{type(one_err).__name__}: {str(one_err)[:70]}"
            time.sleep(COUPANG_API_PAUSE)
        return out, rejected, ""
    except Exception as err:  # 네트워크·인증·서버 오류 — 이번 실행은 여기서 멈춥니다
        return {}, {}, f"{type(err).__name__}: {str(err)[:70]}"
    for one in chunk:
        if one not in out:
            rejected[one] = "변환 결과 없음"
    return out, rejected, ""


def recent_coupang_rejections(cache: dict, today: datetime | None = None) -> dict[str, str]:
    """최근 COUPANG_REJECT_RETRY_DAYS 안에 API가 거부한 딜 id → 확인일."""
    today = today or now_kst()
    cutoff = (today - timedelta(days=COUPANG_REJECT_RETRY_DAYS)).strftime("%Y-%m-%d")
    out: dict[str, str] = {}
    for row in cache.get("rejected_api") or []:
        iid = str(row.get("deal_id") or "")
        when = str(row.get("checked_at") or "")[:10]
        if iid and when >= cutoff:
            out[iid] = when
    return out


def coupang_api_targets(items: list[dict], registry: dict[str, dict], rejected: dict[str, str]) -> list[dict]:
    """아직 파트너스 링크가 없는 ‘쿠팡 상품 페이지’ 항목만 (중복 주소는 한 번에 처리)."""
    out: list[dict] = []
    seen: set[str] = set()
    for it in items:
        if not is_hotdeal(it) or it.get("coupang_partner_url"):
            continue
        iid = str(it.get("id") or "")
        url = str(it.get("url") or "")
        if not iid or not url or iid in registry or iid in rejected or iid in seen:
            continue
        if url_host(url) not in COUPANG_PRODUCT_HOSTS:
            continue
        if not urllib.parse.urlsplit(url).path.startswith("/vp/products/"):
            continue  # 상품 페이지 주소만 딥링크로 바꿀 수 있습니다 (검색·기획전 주소 제외)
        seen.add(iid)
        out.append(it)
    return out


def convert_coupang_links(items: list[dict], registry: dict[str, dict], quiet: bool = False) -> dict:
    """아직 파트너스 링크가 없는 쿠팡 상품을 Open API 딥링크로 바꿉니다.

    · 키가 없으면 아무 것도 하지 않고 기존 캐시만 씁니다(오류 없음).
    · API가 실패해도 수집은 계속합니다(그 실행만 건너뜀).
    · 성공: 항목의 coupang_partner_url 과 registry(딜 id → 링크) · 캐시 파일을 같이 갱신합니다.
    · 거부: 캐시의 rejected_api 에 날짜와 함께 남기고, 원문 주소는 그대로 둡니다.
    """
    stats = {
        "enabled": False,
        "requested": 0,
        "converted": 0,
        "rejected": 0,
        "skipped_recent": 0,
        "error": "",
        "note": "",
    }
    access_key, secret_key = coupang_api_keys()
    if not (access_key and secret_key):
        stats["note"] = "API 키 없음 — data/coupang_links.json 캐시만 사용"
        if not quiet:
            print("[쿠팡 API] 키 없음 — 기존 발급 링크 캐시만 사용합니다")
        return stats
    stats["enabled"] = True

    cache = load_coupang_cache()
    rejected_recent = recent_coupang_rejections(cache)
    stats["skipped_recent"] = len(rejected_recent)
    targets = coupang_api_targets(items, registry, rejected_recent)
    if not targets:
        stats["note"] = "새로 변환할 쿠팡 상품 없음"
        if not quiet:
            print(f"[쿠팡 API] 새로 변환할 쿠팡 상품 없음 (이번주 거부 {len(rejected_recent)}건은 건너뜀)")
        return stats
    stats["requested"] = len(targets)

    url_of: dict[str, list[dict]] = {}
    for it in targets:
        url_of.setdefault(str(it["url"]), []).append(it)

    converted: dict[str, str] = {}
    failed: dict[str, str] = {}
    todo = list(url_of)
    for start in range(0, len(todo), COUPANG_API_BATCH):
        chunk = todo[start:start + COUPANG_API_BATCH]
        got, bad, err = coupang_convert_chunk(chunk, access_key, secret_key)
        converted.update(got)
        failed.update(bad)
        if err:
            stats["error"] = err
            break  # 이번 실행은 여기서 멈추고, 이미 받은 링크만 반영합니다
        time.sleep(COUPANG_API_PAUSE)

    # ---- 성공한 링크 반영 ----
    today = now_kst()
    stamp = today.strftime("%Y-%m-%d")
    issued_at = today.isoformat(timespec="seconds")
    new_links: list[dict] = []
    for url, short in converted.items():
        for it in url_of.get(url, []):
            iid = str(it.get("id") or "")
            it["coupang_partner_url"] = short
            if not iid:
                continue
            registry[iid] = {"deal_id": iid, "coupang_partner_url": short}
            new_links.append(
                {
                    "deal_id": iid,
                    "title": str(it.get("title") or "")[:120],
                    "coupang_partner_url": short,
                    "coupang_url": url,
                    "deal_price": it.get("price", ""),
                    "source": it.get("mall") or it.get("source") or "쿠팡",
                    "status": "issued",
                    "issued_via": "openapi",
                    "issued_at": issued_at,
                }
            )
    stats["converted"] = len(new_links)
    stats["rejected"] = len({str(it.get("id")) for url in failed for it in url_of.get(url, []) if it.get("id")})

    # ---- 캐시 저장 (새 링크 · 거부 기록) ----
    if new_links or failed:
        cache = load_coupang_cache()
        have = {str(link.get("deal_id") or "") for link in cache.get("links") or []}
        for link in new_links:
            if link["deal_id"] not in have:
                cache["links"].append(link)
                have.add(link["deal_id"])
        rej_map = {str(row.get("deal_id") or ""): row for row in cache.get("rejected_api") or []}
        for url, reason in failed.items():
            for it in url_of.get(url, []):
                iid = str(it.get("id") or "")
                if iid:
                    rej_map[iid] = {"deal_id": iid, "coupang_url": url, "reason": reason, "checked_at": stamp}
        cache["rejected_api"] = [row for row in rej_map.values() if row.get("deal_id")]
        cache["api"] = {
            "last_run": issued_at,
            "partner_id": COUPANG_API_PARTNER_ID,
            "converted": len(new_links),
            "rejected": len({row.get("coupang_url") for row in rej_map.values() if row.get("checked_at") == stamp}),
            "error": stats["error"],
        }
        try:
            save_coupang_cache(cache)
        except OSError as err:
            stats["error"] = stats["error"] or f"캐시 저장 실패: {err}"

    if not stats["note"]:
        notes = [f"새 링크 {stats['converted']}건"]
        if stats["rejected"]:
            notes.append(f"쿠팡 거부 {stats['rejected']}건(원문 주소 유지)")
        if rejected_recent:
            notes.append(f"최근 거부로 건너뀸 {len(rejected_recent)}건")
        if stats["error"]:
            notes.append("API 오류 — 다음 실행에 재시도")
        stats["note"] = " · ".join(notes)
    if not quiet:
        print(
            f"[쿠팡 API] 변환 요청 {stats['requested']}건 → 신규 {stats['converted']}건 · "
            f"거부 {stats['rejected']}건"
            + (f" · 오류 {stats['error']}" if stats["error"] else "")
        )
    return stats
def load_goldbox_manual() -> tuple[list[dict], str]:
    """data/goldbox_manual.json → 핫딜 항목 목록. 골드박스는 봇 차단이라 사람이 확인한 카드만 넣습니다."""
    try:
        raw = json.loads(GOLDBOX_MANUAL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], "data/goldbox_manual.json 없음"
    except (json.JSONDecodeError, OSError) as err:
        return [], f"data/goldbox_manual.json 읽기 실패: {err}"
    items: list[dict] = []
    expired = 0
    now = now_kst()
    for deal in raw.get("deals") or []:
        iid = str(deal.get("id") or "").strip()
        title = str(deal.get("title") or "").strip()
        tier = deal.get("tier") or ("baby" if deal.get("category") == "hotdeal_baby" else "living")
        if not iid or not title or tier not in ("baby", "living"):
            continue
        expires_at = str(deal.get("expires_at") or "").strip()
        if expires_at and is_expired(expires_at, now):
            expired += 1  # 마감 시각이 지난 골드박스 딜은 자동 제외
            continue
        img = str(deal.get("image") or "").strip()
        if img and ("://" in img or ".." in img or not (BASE_DIR / img).exists()):
            img = ""  # 로컬 파일이 실제로 있을 때만 지정값을 씁니다 (없으면 image_url 로 내려받음)
        items.append({
            "id": iid,
            "category": deal_category(tier),
            "tier": tier,
            "sub": "육아" if tier == "baby" else "생필품",
            "board": deal.get("board", ""),
            "title": title,
            "summary": deal.get("summary", ""),
            "price": deal.get("price", ""),
            "original_price": deal.get("original_price", ""),
            "discount": deal.get("discount", ""),
            "price_note": deal.get("price_note", ""),
            "deal_until": deal.get("deal_until") or expires_at or deal.get("deadline", ""),
            "kind": deal.get("kind", "할인" if deal.get("discount") else "꿀템"),
            "reviews": deal.get("reviews", ""),
            "checked_at": deal.get("posted", ""),
            "source": deal.get("source", "쿠팡 골드박스"),
            "source_key": deal.get("source_key", "goldbox"),
            # 골드박스(쿠팡)는 구매 동선을 쿠팡 파트너스 링크(coupang_partner_url) 하나로 보내므로 url 이 비어 있고,
            # 토스쇼핑 등 다른 몰 항목은 수기 등록 시 적어 둔 원문·쉐어링크(url)를 그대로 씁니다.
            "url": str(deal.get("url") or "").strip(),
            # 토스쇼핑 원문 상품 주소(쉐어링크로 등록한 토스 딜과 같은 상품을 게시판에서 자동 수집한 항목을 거를 때 씁니다)
            "product_url": str(deal.get("product_url") or "").strip(),
            "posted": deal.get("posted", ""),
            "deadline": deal.get("deadline", ""),
            "expires_at": expires_at,
            "comments": 0,
            "matched": [],
            "tags": deal.get("tags") or [],
            "image": img,
            "image_url": str(deal.get("image_url") or "").strip(),
        })
    note = f"{len(items)}건" + (f" · 만료 {expired}건 제외" if expired else "")
    return items, note


def load_baby_picks() -> tuple[list[dict], str]:
    """data/baby_picks.json → 육아 꿀템·할인 큐레이션 카드.

    원가·할인가·할인율은 사람이 쿠팡 상품 화면에서 확인한 값만 적습니다.
    확인되지 않은 값은 비워 두고, 기한 없이 계속 파는 상품은 deal_until='상시' 로 정직하게 표기합니다.
    썸네일은 img/ 아래에 직접 넣어 둔 파일만 씁니다(없으면 텍스트 카드).
    """
    try:
        raw = json.loads(BABY_PICKS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], "data/baby_picks.json 없음"
    except (json.JSONDecodeError, OSError) as err:
        return [], f"data/baby_picks.json 읽기 실패: {err}"
    items: list[dict] = []
    expired = 0
    now = now_kst()
    for p in raw.get("items") or []:
        iid = str(p.get("id") or "").strip()
        title = str(p.get("title") or "").strip()
        if not iid or not title:
            continue
        expires_at = str(p.get("expires_at") or "").strip()
        if expires_at and is_expired(expires_at, now):
            expired += 1  # 마감 시각이 지난 큐레이션 항목은 자동 제외
            continue
        img = str(p.get("image") or "").strip()
        if img and ("://" in img or ".." in img or not (BASE_DIR / img).exists()):
            img = ""
        items.append(
            {
                "id": iid,
                "category": "hotdeal_baby",
                "tier": "baby",
                "sub": "육아",
                "board": p.get("board", ""),
                "title": title,
                "summary": p.get("summary", ""),
                "price": p.get("price", ""),
                "original_price": p.get("original_price", ""),
                "discount": p.get("discount", ""),
                "price_note": p.get("price_note", ""),
                "deal_until": p.get("deal_until") or expires_at,
                "kind": p.get("kind") or ("할인" if p.get("discount") else "꿀템"),
                "reviews": p.get("reviews", ""),
                "checked_at": p.get("checked_at", ""),
                "source": p.get("source", "쿠팡"),
                "source_key": "baby_picks",
                "url": p.get("url", ""),
                "posted": p.get("checked_at", ""),
                "expires_at": expires_at,
                "priority": int(p.get("priority", 50)),
                "comments": 0,
                "matched": [],
                "tags": p.get("tags") or [],
                "image": img,
                "image_url": p.get("image_url", ""),
            }
        )
    note = f"{len(items)}건" + (f" · 만료 {expired}건 제외" if expired else "")
    return items, note


def load_events_manual() -> tuple[list[dict], str]:
    """data/events_manual.json → 무료 체험·이벤트 카드.

    매일 11:00 경품·이벤트 루틴에서 찾은 ‘누구나 참여 가능한 공개 이벤트·체험·공모전’을
    여기에 적으면 자동 수집(childcare_event·childcare_edu·ddalkak)과 합쳐집니다.
    · 파일이 없거나 빈 배열([])·{"events": []}이어도 오류 없이 0건으로 넘어갑니다.
    · expires_at(ISO 8601 KST) 또는 deadline(YYYY-MM-DD)이 지난 항목은 자동 제외합니다.
    · 커뮤니티 게시판 주소·제휴 링크·로그인 필수·개인정보 항목은 버립니다.
    """
    try:
        raw = json.loads(EVENTS_MANUAL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], "data/events_manual.json 없음"
    except (json.JSONDecodeError, OSError) as err:
        return [], f"data/events_manual.json 읽기 실패: {err}"
    if isinstance(raw, list):
        rows = raw
    elif isinstance(raw, dict):
        rows = raw.get("events") if isinstance(raw.get("events"), list) else raw.get("items") or []
    else:
        rows = []
    items: list[dict] = []
    expired = skipped = 0
    now = now_kst()
    for row in rows:
        if not isinstance(row, dict):
            skipped += 1
            continue
        iid = str(row.get("id") or "").strip()
        title = norm(str(row.get("title") or ""))
        url = sanitize_url(str(row.get("url") or "").strip())
        if not iid or not title or not url:
            skipped += 1  # id·제목·공식 원문 링크가 없는 행은 게시하지 않음
            continue
        if not iid.startswith("event-"):
            iid = f"event-manual-{iid}"
        deadline = parse_day(str(row.get("deadline") or ""), now)
        expires_at = str(row.get("expires_at") or "").strip()
        if not deadline and expires_at:
            deadline = expires_at[:10] if parse_expires_at(expires_at) else ""
        if not expires_at and deadline:
            expires_at = event_expires_at(deadline)
        if (expires_at and is_expired(expires_at, now)) or (
            deadline and (days_left(deadline, now) or 0) < 0
        ):
            expired += 1  # 마감 지난 이벤트는 자동 제외
            continue
        items.append(
            {
                "id": iid,
                "category": "event",
                "title": title,
                "summary": norm(str(row.get("summary") or "")),
                "prize": norm(str(row.get("prize") or "")) or "상세 페이지 확인",
                "host": norm(str(row.get("organizer") or row.get("host") or "")),
                "source": norm(str(row.get("source") or "이벤트 안내")),
                "source_key": "events_manual",
                "url": url,
                "deadline": deadline,
                "expires_at": expires_at,
                "posted": parse_day(str(row.get("posted") or ""), now),
                "tags": [str(t) for t in (row.get("tags") or []) if str(t).strip()][:5],
            }
        )
    note = f"{len(items)}건"
    if expired:
        note += f" · 만료 {expired}건 제외"
    if skipped:
        note += f" · 부적합 {skipped}건 제외"
    return items, note


def attach_coupang_links(items: list[dict], registry: dict[str, dict]) -> tuple[int, int]:
    """딜 id 가 맞는 항목에 쿠팡 파트너스 링크를 붙입니다. (붙인 수, 버린 수)"""
    attached = dropped = 0
    for it in items:
        link = registry.get(str(it.get("id", "")))
        if not link:
            it.pop("coupang_partner_url", None)
            continue
        url = str(link.get("coupang_partner_url") or "").strip()
        if not is_our_coupang_link(url) or is_forbidden_affiliate(url):
            it.pop("coupang_partner_url", None)
            dropped += 1
            continue
        it["coupang_partner_url"] = url
        attached += 1
    return attached, dropped


def dedupe(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for it in items:
        key = re.sub(r"[\s\[\](){}·,\-~/]+", "", it["title"]).lower()[:40]
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def toss_product_key(url: str) -> str:
    """토스쇼핑 상품 주소(.../t/{상품번호}, .../i/{상품번호})에서 상품 식별자를 꺼냅니다."""
    m = re.search(r"toss\.shopping/(?:t|i)/(\d+)", str(url or ""))
    return f"toss:{m.group(1)}" if m else ""


def run(args) -> int:
    started = now_kst()
    sources: list[dict] = []
    all_items: list[dict] = []

    jobs = [
        (DEAL_FEED_KEY, "핫딜 게시판(쇼핑몰 원문 링크)", lambda: collect_deal_feed(args.feed_pages)),
        ("childcare", "아이사랑 지자체 출산지원금", collect_local_benefits),
        ("childcare_news", "아이사랑 정책뉴스", collect_policy_news),
        ("childcare_event", "아이사랑 이벤트", collect_childcare_events),
        ("childcare_edu", "아이사랑 행사·교육", collect_childcare_programs),
        ("ddalkak", "딸깍", collect_ddalkak),
    ]

    for idx, (key, label, fn) in enumerate(jobs, start=1):
        t0 = time.time()
        try:
            items, note = fn()
            ms = int((time.time() - t0) * 1000)
            all_items.extend(items)
            sources.append(
                {"key": key, "label": label, "ok": True, "items": len(items), "note": note, "ms": ms}
            )
            if not args.quiet:
                print(f"[{idx}/{len(jobs)}] {label:<26} ok   매칭 {len(items):>2}건  ({ms}ms)")
        except Exception as err:  # 소스 하나가 죽어도 나머지는 계속
            ms = int((time.time() - t0) * 1000)
            sources.append(
                {"key": key, "label": label, "ok": False, "items": 0, "note": f"{type(err).__name__}: {err}", "ms": ms}
            )
            if not args.quiet:
                print(f"[{idx}/{len(jobs)}] {label:<26} FAIL {type(err).__name__}: {err}")

    seed_items = load_seed_benefits()
    all_items.extend(seed_items)

    # 골드박스 수기 등록 딜 (봇 차단으로 collect.py 가 직접 읽지 못하는 소스) 을 핫딜 목록에 병합
    goldbox_items, goldbox_note = load_goldbox_manual()
    if goldbox_items:
        all_items.extend(goldbox_items)
    sources.append({
        "key": "goldbox",
        "label": "쿠팡 골드박스(수기 등록)",
        "ok": True,
        "items": len(goldbox_items),
        "note": goldbox_note,
        "ms": 0,
    })

    # 육아 꿀템·할인 큐레이션 (공개 게시판에 유아용품 딜이 극히 적어, 확인한 상품을 직접 등록)
    baby_picks, baby_note = load_baby_picks()
    if baby_picks:
        all_items.extend(baby_picks)
    sources.append({
        "key": "baby_picks",
        "label": "육아 꿀템·할인 큐레이션(수기 확인)",
        "ok": True,
        "items": len(baby_picks),
        "note": baby_note,
        "ms": 0,
    })

    # 무료 체험·이벤트 수기·외부 연동 (경품 루틴에서 찾은 공개 이벤트·공모전) — data/events_manual.json
    manual_events, manual_note = load_events_manual()
    if manual_events:
        all_items.extend(manual_events)
    sources.append({
        "key": "events_manual",
        "label": "무료 체험·이벤트 등록(공개 이벤트·공모전)",
        "ok": True,
        "items": len(manual_events),
        "note": manual_note,
        "ms": 0,
    })

    # 이벤트 마감일·만료 시각 보강: 마감일이 비어 있으면 제목에서 읽어 보고(YYYY.MM.DD·~ MM/DD),
    # 마감일만 있으면 그날 23:59:59 KST 만료 시각(expires_at)을 붙입니다.
    for it in all_items:
        if it.get("category") != "event":
            continue
        if not it.get("deadline"):
            guessed = extract_event_deadline(str(it.get("title") or ""), posted=str(it.get("posted") or ""), today=now_kst())
            if guessed:
                it["deadline"] = guessed
        if it.get("deadline") and not it.get("expires_at"):
            it["expires_at"] = event_expires_at(it["deadline"])

    # 만료 시각(expires_at)이 지난 항목은 수집 결과에서 제외 — 수기 등록 골드박스·큐레이션 포함 자동 삭제
    now = now_kst()
    all_items = [it for it in all_items if not is_expired(it.get("expires_at"), now)]

    # 마감 지난 이벤트·핫딜은 내림 (deadline 날짜, 없으면 expires_at 날짜)
    today = now
    for it in all_items:
        day_value = it.get("deadline") or (str(it.get("expires_at") or "")[:10] if it.get("expires_at") else "")
        if day_value:
            it["days_left"] = days_left(day_value, today)
            it["dday"] = dday_label(it["days_left"])
    all_items = [it for it in all_items if it.get("days_left") is None or it["days_left"] >= 0]

    # 오래된 핫딜 정리 (딜이 끝났을 가능성이 높은 글)
    cutoff = (today - timedelta(days=HOTDEAL_MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    all_items = [
        it
        for it in all_items
        if not (is_hotdeal(it) and it.get("posted") and it["posted"] < cutoff)
    ]
    all_items = dedupe(all_items)
    # 같은 이벤트를 두 번(자동 수집 + 수기 등록) 올린 경우 주소가 같은 것도 하나만 남깁니다 — 첫번째가 우선
    seen_event_url: set[str] = set()
    deduped_events: list[dict] = []
    for it in all_items:
        if it.get("category") == "event" and it.get("url"):
            u = str(it.get("url"))
            if u in seen_event_url:
                continue
            seen_event_url.add(u)
        deduped_events.append(it)
    all_items = deduped_events
    # 같은 상품을 두 번 올린 글은 첫번째(최신)만 남깁니다 — 쇼핑몰 원문 주소가 같은 딜
    seen_url: set[str] = set()
    deduped: list[dict] = []
    for it in all_items:
        u = str(it.get("url") or "")
        if is_hotdeal(it) and u:
            if u in seen_url:
                continue
            seen_url.add(u)
        deduped.append(it)
    all_items = deduped
    # 수기 등록한 토스 딜(쉐어링크)과 같은 토스 상품을 게시판에서 자동 수집해 온 경우 — 수기 딜만 남깁니다
    # (원문 URL 로 먼저 올라온 같은 상품 카드를 사용자 쉐어링크 카드로 교체하는 효과)
    manual_toss_keys = {
        k
        for it in all_items
        if is_hotdeal(it) and it.get("source_key") == "toss"
        for k in (toss_product_key(it.get("url")), toss_product_key(it.get("product_url")))
        if k
    }
    if manual_toss_keys:
        all_items = [
            it
            for it in all_items
            if not (
                is_hotdeal(it)
                and it.get("source_key") != "toss"
                and toss_product_key(it.get("url")) in manual_toss_keys
            )
        ]
    # 게시하면 안 되는 링크(게시판·타인 제휴)를 가진 핫딜은 내립니다
    all_items = [it for it in all_items if not is_hotdeal(it) or is_publishable_deal(it)]

    # 정렬: 최신순으로 한 번 정렬한 뒤, 지원금 → 육아 핫딜 → 생필품 핫딜 → 이벤트 순서로 안정 정렬
    all_items.sort(key=lambda it: it.get("posted") or "", reverse=True)
    all_items.sort(
        key=lambda it: (
            CAT_ORDER.get(it["category"], 9),
            # 지원금은 중요도(priority), 핫딜은 육아 큐레이션 우선순위(기본 99)
            it.get("priority", 99) if it["category"] in ("benefit",) + HOTDEAL_CATS else 0,
        )
    )

    # 쿠팡 파트너스 링크 붙이기 — data/coupang_links.json 에 등록된 우리 발급 링크만 (딜 id 매칭)
    coupang_registry, coupang_note = load_coupang_links()
    coupang_attached, coupang_dropped = attach_coupang_links(all_items, coupang_registry)

    # 쿠팡 상품 중 아직 파트너스 링크가 없는 것은 Open API 로 자동 변환합니다.
    #   환경변수 COUPANG_ACCESS_KEY·COUPANG_SECRET_KEY 가 없으면 조용히 건너뜁니다(기존 캐시만 사용).
    coupang_api = convert_coupang_links(all_items, coupang_registry, args.quiet)
    if coupang_api["enabled"]:
        sources.append(
            {
                "key": "coupang_api",
                "label": "쿠팡 파트너스 Open API 자동 변환",
                "ok": not coupang_api["error"],
                "items": coupang_api["converted"],
                "note": coupang_api["note"],
                "ms": 0,
            }
        )
    # 이번 실행에서 API로 새로 받은 링크까지 포함한 최종 계산은 counts['hotdeal_coupang'] 에서 합니다.

    # 외부 제휴·추천인 링크는 게시하지 않습니다 (링크프라이스·타인 lptag·추천인 파라미터)
    for it in all_items:
        it["url"] = sanitize_url(it.get("url", ""))
        if it.get("apply_url"):
            it["apply_url"] = sanitize_url(it["apply_url"])

    # ---- 핫딜 축소 방지 안전장치 ----
    #   GitHub Actions 러너에서 핫딜 게시판이 차단되면 핫딜이 4건으로 줄고 썸네일까지 지워지는 일이 있었습니다.
    #   collect.py 자체가 이 경우 직전 data.json 의 핫딜·이미지를 그대로 보존합니다.
    prev_payload = load_prev_payload()
    guard = apply_hotdeal_guard(all_items, sources, prev_payload)
    if guard["triggered"]:
        # 보존한 항목이 섞였으므로 정렬을 다시 맞춥니다
        all_items.sort(key=lambda it: it.get("posted") or "", reverse=True)
        all_items.sort(key=lambda it: CAT_ORDER.get(it["category"], 9))
        sources.append(
            {
                "key": "hotdeal_guard",
                "label": "핫딜 보존 안전장치",
                "ok": True,
                "items": guard["preserved"],
                "note": f"{guard['reason']} → 직전 {guard['prev_hotdeal']}건 중 {guard['preserved']}건 보존"
                + (f" · 21일 지난 {guard['dropped_old']}건 제외" if guard["dropped_old"] else ""),
                "ms": 0,
            }
        )
        if not args.quiet:
            print(f"[안전장치] {guard['reason']} → 직전 핫딜 {guard['preserved']}건 보존(썸네일 유지)")

    # 장소 대표 사진은 핫딜 썸네일과 같은 img/ 예산을 함께 씁니다 → 장소 사진 수를 빼고 한도를 정합니다
    places, place_regions, places_updated = load_places()
    place_img_count = len({p["image"] for p in places if p.get("image")})

    # 썸네일 수집 — 정렬이 끝난 뒤라 목록에 남은 핫딜만 받고, 빠진 딜의 옛 파일은 지웁니다
    for it in all_items:
        it.setdefault("image", "")
        it.setdefault("image_url", "")
    image_stats = {"hotdeals": 0, "with_image": 0, "new": 0, "reused": 0, "removed": 0, "files": 0}
    if not args.no_images:
        thumb_limit = max(10, min(IMG_THUMB_TARGET, IMG_MAX_FILES - place_img_count - 2))
        image_stats = collect_images(all_items, args.quiet, limit=thumb_limit)
        image_stats["place_files"] = place_img_count
        image_stats["thumb_limit"] = thumb_limit
        image_stats["all_files"] = count_img_files()

    # 썸네일을 받으려고 들고 있던 내부용 임시 값(게시글 주소 등)은 데이터에 남기지 않습니다
    for it in all_items:
        for key in [k for k in list(it) if str(k).startswith("_")]:
            it.pop(key, None)

    hotdeals = [i for i in all_items if is_hotdeal(i)]
    baby_deals = [i for i in hotdeals if i["category"] == "hotdeal_baby"]
    living_deals = [i for i in hotdeals if i["category"] == "hotdeal_living"]
    benefit_items = [i for i in all_items if i["category"] == "benefit"]
    benefit_group_counts = {
        g: sum(1 for i in benefit_items if i.get("benefit_group") == g) for g in BENEFIT_GROUPS
    }
    # 몰별 건수 (화면·검증용) — 게시판 이름은 빠지고 실제 쇼핑몰 이름만 셉니다
    mall_counts: dict[str, int] = {}
    for i in hotdeals:
        name = str(i.get("source") or "기타")
        mall_counts[name] = mall_counts.get(name, 0) + 1
    counts = {
        "total": len(all_items),
        "benefit": sum(1 for i in all_items if i["category"] == "benefit"),
        "hotdeal_baby": len(baby_deals),
        "hotdeal_living": len(living_deals),
        "hotdeal": len(hotdeals),
        "hotdeal_coupang": sum(1 for i in hotdeals if i.get("coupang_partner_url")),
        "hotdeal_image": sum(1 for i in hotdeals if i.get("image")),
        "hotdeal_preserved": sum(1 for i in hotdeals if i.get("preserved")),
        "hotdeal_malls": dict(sorted(mall_counts.items(), key=lambda kv: -kv[1])),
        "event": sum(1 for i in all_items if i["category"] == "event"),
        "benefit_groups": benefit_group_counts,
        "place": len(places),
        "place_paid": sum(1 for p in places if p.get("paid")),
        "place_festival": sum(1 for p in places if p.get("kind") == "축제"),
        "place_ticket": sum(1 for p in places if p.get("ticket_url")),
        "place_coupang": sum(1 for p in places if p.get("ticket_coupang")),
        "place_image": sum(1 for p in places if p.get("image")),
        "place_image_url": sum(1 for p in places if p.get("image_url")),
        "place_image_any": sum(1 for p in places if p.get("image_url") or p.get("image")),
        "place_image_files": place_img_count,
    }

    ok_count = sum(1 for s in sources if s["ok"])
    payload = {
        "service": {
            "name": "육아살림",
            "tagline": "육아 지원금 · 육아 핫딜 · 생필품 핫딜 · 아이와 갈만한 곳을 한 곳에",
            "disclaimer": "지원금 정보는 정부·공공기관 공개 자료를 정리한 것입니다. 금액과 조건은 바뀔 수 있으니 신청 전 공식 사이트에서 확인하세요.",
            "place_disclaimer": "장소의 운영시간·요금·축제 기간은 공식 안내를 확인해 등록했지만 바뀔 수 있습니다. 유료 시설의 예매가·할인은 예매처와 날짜에 따라 달라지니 결제 전에 예매 화면에서 확인하세요.",
        },
        "generated_at": started.isoformat(timespec="seconds"),
        "generated_label": started.strftime("%Y-%m-%d %H:%M"),
        "counts": counts,
        "sources": sources,
        "sources_ok": ok_count,
        "sources_total": len(sources),
        "places_updated": places_updated,
        "place_regions": place_regions,
        "benefit_groups": list(BENEFIT_GROUPS),
        "partner": {
            "name": "쿠팡 파트너스",
            "partner_id": COUPANG_PARTNER_ID,
            "partner_ids": list(COUPANG_PARTNER_IDS),
            "linked_items": counts["hotdeal_coupang"],
            "dropped_links": coupang_dropped,
            "note": coupang_note,
            "auto": {
                "enabled": coupang_api["enabled"],
                "requested": coupang_api["requested"],
                "converted": coupang_api["converted"],
                "rejected": coupang_api["rejected"],
                "error": coupang_api["error"],
                "note": coupang_api["note"],
            },
            "disclosure": COUPANG_DISCLOSURE,
        },
        "images": image_stats,
        "hotdeal_guard": guard,
        "items": all_items,
        "places": places,
    }

    if args.check_benefits:
        checked = []
        urls = sorted({i["url"] for i in seed_items if i.get("url")})
        for u in urls:
            t0 = time.time()
            try:
                http_get(u, timeout=15)
                checked.append({"url": u, "ok": True, "ms": int((time.time() - t0) * 1000)})
            except Exception as err:
                checked.append({"url": u, "ok": False, "error": str(err)})
            time.sleep(0.5)
        payload["benefit_source_check"] = checked
        if not args.quiet:
            for c in checked:
                print(("  출처 ok   " if c["ok"] else "  출처 FAIL ") + c["url"][:90])

    DATA_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    if not args.quiet:
        print(f"\n저장: {DATA_JSON.relative_to(BASE_DIR.parent.parent)}  ({counts['total']}건 + 장소 {counts['place']}곳)")

    if not args.no_html:
        inject_into_html(payload, args.quiet)

    ok = ok_count > 0
    if not args.quiet:
        print(
            f"소스 성공 {ok_count}/{len(sources)} · 지원금 {counts['benefit']} "
            f"({', '.join(f'{g} {n}' for g, n in benefit_group_counts.items())}) · "
            f"핫딜 {counts['hotdeal']}(육아 {counts['hotdeal_baby']} · 생필품 {counts['hotdeal_living']} · "
            f"쿠팡파트너스 {counts['hotdeal_coupang']} · 썸네일 {counts['hotdeal_image']}) · 이벤트 {counts['event']} · "
            f"장소 {counts['place']}(유료 {counts['place_paid']} · 축제 {counts['place_festival']} · 예매링크 {counts['place_ticket']} · 쿠팡예매 {counts['place_coupang']} · 사진 {counts['place_image']})"
        )
    return 0 if ok else 2


def inject_into_html(payload: dict, quiet: bool = False) -> None:
    if not INDEX_HTML.exists():
        if not quiet:
            print("index.html 이 없어 내장 데이터 갱신은 건너뜁니다.")
        return
    html_text = INDEX_HTML.read_text(encoding="utf-8")
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    pattern = re.compile(r"(/\*__DATA_BEGIN__\*/)(.*?)(/\*__DATA_END__\*/)", re.S)
    if not pattern.search(html_text):
        if not quiet:
            print("index.html 에 데이터 마커가 없어 건너뜁니다.")
        return
    new_text = pattern.sub(lambda m: m.group(1) + blob + m.group(3), html_text, count=1)
    INDEX_HTML.write_text(new_text, encoding="utf-8")
    if not quiet:
        print(f"index.html 내장 데이터 갱신 완료 ({len(blob):,} bytes)")


def main() -> int:
    p = argparse.ArgumentParser(description="육아살림 데이터 수집기 (표준 라이브러리만 사용)")
    p.add_argument("--out", default=None, help="data.json 경로 변경")
    p.add_argument("--no-html", action="store_true", help="index.html 내장 데이터는 건드리지 않음")
    p.add_argument("--check-benefits", action="store_true", help="지원금 출처 URL 접속 확인")
    p.add_argument("--feed-pages", type=int, default=12, help="핫딜 게시판 게시판당 확인할 페이지 수")
    p.add_argument("--no-images", action="store_true", help="핫딜 썸네일 수집을 건너뜀")
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    if args.out:
        global DATA_JSON
        DATA_JSON = Path(args.out)
    try:
        return run(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
