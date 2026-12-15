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
  6. 육아·생필품 핫딜 확대 기준(건수) 검사 (hotdeal_baby / hotdeal_living 분리)
  7. 「아이와 갈만한 곳」 데이터 정합성(좌표·주소·공식 URL·지역 커버리지)
  8. 상대경로 <a href> 금지(미니앱 링크 유실 방지)
  9. 핫딜 썸네일: img/ 경로·확장자·매직바이트·5MB 이하·파일 수(80개 이하)
  10. 제휴/추천인 코드·외부 스크립트 삽입 여부 검사(보안 규칙)
"""
import json
import re
import sys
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
MIN_PLACES = 20        # 아이와 갈만한 곳 최소 등록 곳수
IMG_DIR = BASE / "img"
IMG_EXTS = ("jpg", "png", "webp", "gif", "svg")
IMG_MAX_FILES = 80     # img/ 파일 수 상한 (미니앱 폴더 업로드 제한)
IMG_MAX_THUMBS = 60    # 썸네일을 붙이는 핫딜 최대 건수 (이 위는 이미지 없이 카드만)
IMG_MAX_BYTES = 5 * 1024 * 1024  # 1개당 5MB
errors, warnings = [], []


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

    img_files = sorted(p for p in IMG_DIR.glob("*") if p.is_file()) if IMG_DIR.exists() else []
    if len(img_files) > IMG_MAX_FILES:
        errors.append(f"img/ 파일이 상한({IMG_MAX_FILES}개) 초과: {len(img_files)}개")
    referenced = {p.name for p in (BASE / i["image"] for i in with_image if str(i["image"]).startswith("img/"))}
    for f in img_files:
        if f.name not in referenced:
            warnings.append(f"목록에 없는 옛 이미지 파일: img/{f.name} (collect.py 가 정리)")
    for f in img_files:
        if f.suffix.lower().lstrip(".") not in IMG_EXTS:
            errors.append(f"img/ 에 허용 외 확장자 파일: img/{f.name}")
    if with_image and "card-media" not in html:
        errors.append("데이터에 썸네일이 있는데 index.html 에 썸네일(.card-media) 렌더링이 없음")
    data_images = (payload.get("images") or {})
    if with_image and data_images.get("with_image") != len([i for i in with_image if i.get("category") in HOTDEAL_CATS]):
        warnings.append("images 통계와 실제 썸네일 건수가 다름(수집 후 재실행 필요)")

    # 9) 보안 검사 — 제휴·추천인·외부 스크립트
    forbidden = [
        ("partners.coupang.com", "쿠팡 파트너스 링크(승인 전 금지)"),
        ("link.coupang.com", "쿠팡 링크(승인 전 금지)"),
        ("referral", "추천인 코드"),
        ("utm_source=affiliate", "제휴 트래킹 파라미터"),
    ]
    for needle, why in forbidden:
        if needle in html.lower():
            errors.append(f"금지 패턴 발견: {why} ({needle})")
    ext_scripts = re.findall(r'<script[^>]+src="([^"]+)"', html)
    if ext_scripts:
        warnings.append("외부 스크립트: " + ", ".join(ext_scripts))
    if "googlesyndication" in html:
        errors.append("애드센스 코드가 승인 전에 삽입됨")

    # 결과
    print(f"검사 항목: html {len(html):,}b · items {len(items)}건 · places {len(places)}곳 · ids {len(parser.ids)}개")
    print("카테고리: " + ", ".join(f"{k} {v}" for k, v in (counts or {}).items()))
    print("핫딜: 총 {}건 (육아 {} · 생필품 {})".format(len(hotdeals), len(baby), len(living)))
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
