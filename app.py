import streamlit as st
import requests
import xml.etree.ElementTree as ET
from datetime import datetime
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import re
from google import genai
from google.genai import types
from tavily import TavilyClient

# 1. 페이지 기본 설정
st.set_page_config(
    page_title="WEBGATE 해외 거래선 심층 분석기",
    page_icon="🔍",
    layout="wide"
)

st.title("🔍 WEBGATE 해외 거래선 & 시장 심층 분석기")
st.markdown("거래선의 **회사명**과 **홈페이지 URL**을 입력하면, 웹사이트 본문 · **Apollo.io** · **Hunter.io** · **관세청 수출통계** · **일본 e-Stat 무역통계** · **Tavily 실시간 검색** · **Google Search**를 결합해 **기업 체급, 주력사업, 실무 담당자 연락처, WEBGATE 최적 제안 전략**을 분석합니다.")

# 2. API 키 확인 및 Gemini 클라이언트 초기화
if "GEMINI_API_KEY" not in st.secrets:
    st.error("⚠️ Streamlit Secrets에 'GEMINI_API_KEY'가 설정되어 있지 않습니다.")
    st.stop()

client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
APOLLO_API_KEY = st.secrets.get("APOLLO_API_KEY", "")
HUNTER_API_KEY = st.secrets.get("HUNTER_API_KEY", "")
CUSTOMS_API_KEY = st.secrets.get("CUSTOMS_API_KEY", "")
TAVILY_API_KEY = st.secrets.get("TAVILY_API_KEY", "")
ESTAT_API_KEY = st.secrets.get("ESTAT_API_KEY", "")

# 도메인 추출 유틸리티
def extract_domain(url):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    netloc = urlparse(url).netloc.lower()
    return netloc.replace("www.", "") if netloc else ""

# 주요 수출 대상국 -> ISO 2자리 국가코드 매핑 (관세청 API 조회용)
COUNTRY_CODE_MAP = {
    "미국": "US", "usa": "US", "united states": "US",
    "일본": "JP", "japan": "JP",
    "독일": "DE", "germany": "DE",
    "영국": "GB", "uk": "GB", "united kingdom": "GB",
    "프랑스": "FR", "france": "FR",
    "스위스": "CH", "switzerland": "CH",
    "이탈리아": "IT", "italy": "IT",
    "스페인": "ES", "spain": "ES",
    "네덜란드": "NL", "netherlands": "NL",
    "폴란드": "PL", "poland": "PL",
    "베트남": "VN", "vietnam": "VN",
    "태국": "TH", "thailand": "TH",
    "인도네시아": "ID", "indonesia": "ID",
    "말레이시아": "MY", "malaysia": "MY",
    "싱가포르": "SG", "singapore": "SG",
    "필리핀": "PH", "philippines": "PH",
    "인도": "IN", "india": "IN",
    "대만": "TW", "taiwan": "TW",
    "홍콩": "HK", "hong kong": "HK",
    "중국": "CN", "china": "CN",
    "아랍에미리트": "AE", "uae": "AE", "두바이": "AE",
    "사우디아라비아": "SA", "사우디": "SA", "saudi": "SA",
    "튀르키예": "TR", "터키": "TR", "turkey": "TR",
    "호주": "AU", "australia": "AU",
    "캐나다": "CA", "canada": "CA",
    "멕시코": "MX", "mexico": "MX",
    "브라질": "BR", "brazil": "BR",
}

def resolve_country_code(country_text):
    if not country_text:
        return None
    lowered = country_text.lower()
    for key, code in COUNTRY_CODE_MAP.items():
        if key in lowered:
            return code
    return None

# 3-1. 홈페이지 텍스트 크롤링 함수
def scrape_company_website(base_url):
    if not base_url.startswith(("http://", "https://")):
        base_url = "https://" + base_url

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    collected_texts = []
    visited = set()

    def fetch_page(url, label):
        if url in visited:
            return None
        visited.add(url)
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "noscript", "svg", "footer"]):
                tag.decompose()
            text = re.sub(r"\s+", " ", soup.get_text(separator=" ")).strip()
            if text:
                collected_texts.append(f"[{label} - {url}]\n{text[:4000]}")
            return soup
        except Exception:
            return None

    main_soup = fetch_page(base_url, "메인 페이지")
    if not main_soup:
        return None, "⚠️ 홈페이지 직접 접속 차단/무응답 (외부 API 및 검색으로 대체)"

    keywords = ["about", "company", "profile", "product", "solution", "brand", "project", "service", "partner"]
    base_domain = urlparse(base_url).netloc
    sub_links = []

    for a in main_soup.find_all("a", href=True):
        href = a["href"].strip()
        full_url = urljoin(base_url, href)
        parsed = urlparse(full_url)
        if parsed.netloc == base_domain and full_url not in visited:
            if any(k in full_url.lower() or k in a.get_text().lower() for k in keywords):
                sub_links.append((full_url, a.get_text(strip=True)[:30] or "서브페이지"))

    for link, label in sub_links[:4]:
        fetch_page(link, label)

    combined = "\n\n".join(collected_texts)
    return combined[:15000], f"✅ 홈페이지 {len(visited)}페이지 수집"

# 3-2. Apollo.io 기업 및 담당자 조회 함수
def fetch_apollo_data(domain, company_name):
    if not APOLLO_API_KEY or not domain:
        return "Apollo API 키 미설정 또는 도메인 없음", "⚪ Apollo 미사용"

    headers = {
        "Content-Type": "application/json",
        "Cache-Control": "no-cache",
        "X-Api-Key": APOLLO_API_KEY
    }
    results = []
    status_notes = []

    # 1) 기업 정보 Enrich 조회
    try:
        org_resp = requests.get(
            "https://api.apollo.io/api/v1/organizations/enrich",
            headers=headers,
            params={"domain": domain},
            timeout=10
        )
        if org_resp.status_code == 200:
            org = org_resp.json().get("organization") or {}
            if org:
                results.append(
                    f"- 정식법인명: {org.get('name', '미확인')}\n"
                    f"- 산업군: {org.get('industry', '미확인')}\n"
                    f"- 추정 직원 수: {org.get('estimated_num_employees', '미확인')}명\n"
                    f"- 설립연도: {org.get('founded_year', '미확인')}\n"
                    f"- 추정 매출액: {org.get('annual_revenue_printed', '미공개')}\n"
                    f"- 본사 위치: {org.get('city', '')}, {org.get('country', '')}\n"
                    f"- LinkedIn: {org.get('linkedin_url', '없음')}\n"
                    f"- 기업 요약: {org.get('short_description', '')[:400]}"
                )
                status_notes.append("기업DB 확보")
        else:
            status_notes.append(f"기업조회 제한({org_resp.status_code})")
    except Exception:
        status_notes.append("기업조회 오류")

    # 2) 주요 의사결정권자/담당자 검색
    try:
        people_resp = requests.post(
            "https://api.apollo.io/api/v1/mixed_people/search",
            headers=headers,
            json={
                "q_organization_domains": domain,
                "page": 1,
                "per_page": 8
            },
            timeout=10
        )
        if people_resp.status_code == 200:
            people = people_resp.json().get("people") or []
            if people:
                p_lines = []
                for p in people[:8]:
                    name = p.get("name", "이름미상")
                    title = p.get("title", "직책미상")
                    dept = ", ".join(p.get("departments") or [])
                    email = p.get("email") or "이메일 비공개(유료열람)"
                    p_lines.append(f"  * {name} | 직책: {title} | 부서: {dept or '-'} | 이메일: {email}")
                results.append("- Apollo 확인 임직원 목록:\n" + "\n".join(p_lines))
                status_notes.append(f"담당자 {len(people)}명")
        else:
            status_notes.append(f"인물조회 제한({people_resp.status_code})")
    except Exception:
        status_notes.append("인물조회 오류")

    if not results:
        return "Apollo.io 무료 플랜 한도 또는 미등록 기업으로 상세 데이터 없음", f"⚠️ Apollo ({', '.join(status_notes)})"
    return "\n".join(results), f"✅ Apollo ({', '.join(status_notes)})"

# 3-3. Hunter.io 도메인 이메일 & 기업 정보 조회 함수
def fetch_hunter_data(domain):
    if not HUNTER_API_KEY or not domain:
        return "Hunter API 키 미설정 또는 도메인 없음", "⚪ Hunter 미사용"

    try:
        resp = requests.get(
            "https://api.hunter.io/v2/domain-search",
            params={
                "domain": domain,
                "api_key": HUNTER_API_KEY,
                "limit": 10
            },
            timeout=10
        )
        if resp.status_code != 200:
            return f"Hunter.io 조회 불가 (상태코드 {resp.status_code})", f"⚠️ Hunter 응답오류({resp.status_code})"

        data = resp.json().get("data") or {}
        org_name = data.get("organization") or "미확인"
        pattern = data.get("pattern") or "패턴 미확인"
        industry = data.get("industry") or "미확인"
        headcount = data.get("headcount") or "미확인"
        country = data.get("country") or "미확인"
        emails = data.get("emails") or []

        lines = [
            f"- Hunter 등록 기업명: {org_name}",
            f"- 산업 분류 / 규모: {industry} / {headcount}",
            f"- 국가: {country}",
            f"- 사내 이메일 패턴: {pattern}@{domain}" if pattern != "패턴 미확인" else "- 사내 이메일 패턴: 미확인"
        ]

        if emails:
            lines.append("- 발굴된 실무자 이메일 목록:")
            for item in emails[:10]:
                first = item.get("first_name") or ""
                last = item.get("last_name") or ""
                full_name = f"{first} {last}".strip() or "담당자"
                pos = item.get("position") or "직책미상"
                dept = item.get("department") or "-"
                val = item.get("value") or ""
                conf = item.get("confidence") or 0
                lines.append(f"  * {full_name} ({pos} / 부서: {dept}) -> {val} (신뢰도 {conf}%)")
        else:
            lines.append("- 공개 출처에서 발굴된 개별 이메일 없음")

        return "\n".join(lines), f"✅ Hunter (이메일 {len(emails)}건)"
    except Exception as e:
        return f"Hunter.io 연동 중 예외 발생: {e}", "⚠️ Hunter 연결실패"

# 3-4. 관세청 품목별·국가별 수출입실적 조회 함수 (HS Code 852589: CCTV/영상보안카메라 계열)
def fetch_customs_export_data(country_code):
    if not CUSTOMS_API_KEY:
        return "관세청 API 키 미설정", "⚪ 관세청 미사용"
    if not country_code:
        return "국가명이 입력되지 않았거나 국가코드 매핑 대상 외 국가", "⚪ 관세청(국가 미지정)"

    now = datetime.now()
    end_ym = f"{now.year}{now.month:02d}"
    start_month = now.month + 1
    start_year = now.year - 1
    if start_month > 12:
        start_month = 1
        start_year = now.year
    start_ym = f"{start_year}{start_month:02d}"

    try:
        resp = requests.get(
            "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList",
            params={
                "serviceKey": CUSTOMS_API_KEY,
                "strtYymm": start_ym,
                "endYymm": end_ym,
                "hsSgn": "852589",
                "cntyCd": country_code
            },
            timeout=10
        )
        if resp.status_code != 200:
            return f"관세청 서버 응답 오류 ({resp.status_code})", "⚠️ 관세청 응답오류"

        root = ET.fromstring(resp.text)
        result_code = root.findtext(".//resultCode")
        if result_code and result_code != "00":
            err_msg = root.findtext(".//resultMsg") or "인증키 동기화 대기 중 또는 조회 제한"
            return (
                f"관세청 API 메시지: [{result_code}] {err_msg}",
                f"⚠️ 관세청 오류({result_code}: {err_msg})"
            )

        items = root.findall(".//item")
        if not items:
            return f"최근 1년({start_ym}~{end_ym}) 한국 -> {country_code} HS 852589 수출입 통계 데이터 없음", f"✅ 관세청({country_code} 데이터0건)"

        summary_lines = [f"- 조회 기준: 한국 <-> {country_code} / HS Code 852589 (CCTV·영상카메라류) / 기간: {start_ym}~{end_ym}"]
        for item in items:
            ym = item.findtext("year") or ""
            if ym == "총계":
                exp_dlr = int(item.findtext("expDlr") or 0)
                imp_dlr = int(item.findtext("impDlr") or 0)
                summary_lines.append(f"- 기간 총계: 한국 수출액 ${exp_dlr:,} / 한국 수입액 ${imp_dlr:,}")
            else:
                exp_dlr = int(item.findtext("expDlr") or 0)
                summary_lines.append(f"  * {ym}: 수출 ${exp_dlr:,}")

        return "\n".join(summary_lines[:15]), f"✅ 관세청({country_code} 통계 확보)"
    except Exception as e:
        return f"관세청 통계 파싱/연결 보류: {e}", "⚠️ 관세청 연결보류"

# 3-5. 일본 정부 공식 e-Stat API 연동 (일본 거래선 분석 시 자동 호출)
def fetch_japan_estat_trade(country_code):
    if country_code != "JP":
        return "일본 외 국가 분석 - e-Stat 미호출", "⚪ e-Stat(일본 전용)"
    if not ESTAT_API_KEY:
        return "ESTAT_API_KEY 미설정", "⚪ e-Stat 미사용"

    try:
        # e-Stat 통계표 목록 API로 일본 재무성 무역통계(Trade Statistics of Japan) 최신 테이블 확인
        resp = requests.get(
            "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsList",
            params={
                "appId": ESTAT_API_KEY,
                "lang": "E",
                "searchWord": "Trade Statistics of Japan",
                "statsCode": "00350300",  # 일본 재무성(MOF) 무역통계 기관코드
                "limit": 5
            },
            timeout=10
        )
        if resp.status_code != 200:
            return f"e-Stat 서버 응답 오류 ({resp.status_code})", "⚠️ e-Stat 응답오류"

        data = resp.json()
        status = data.get("GET_STATS_LIST", {}).get("RESULT", {}).get("STATUS")
        if status not in (0, 1):
            err_msg = data.get("GET_STATS_LIST", {}).get("RESULT", {}).get("ERROR_MSG", "키 확인 필요")
            return f"e-Stat API 메시지: {err_msg}", f"⚠️ e-Stat 오류({status})"

        table_list = (
            data.get("GET_STATS_LIST", {})
            .get("DATALIST_INF", {})
            .get("TABLE_INF", [])
        )
        if isinstance(table_list, dict):
            table_list = [table_list]

        if not table_list:
            return "e-Stat 일본 무역통계 테이블 조회 결과 없음 (Google Search로 한국산 vs 중국산 동향 보완)", "✅ e-Stat(키 정상/테이블0건)"

        lines = ["- 일본 재무성 관세국(e-Stat) 최신 무역통계 카탈로그 확인됨:"]
        for t in table_list[:3]:
            title = t.get("TITLE", {})
            title_str = title.get("$", str(title)) if isinstance(title, dict) else str(title)
            updated = t.get("UPDATED_DATE", "")
            stat_id = t.get("@id", "")
            lines.append(f"  * [{stat_id}] {title_str} (업데이트: {updated})")

        return "\n".join(lines), "✅ e-Stat(일본 무역통계 연동)"
    except Exception as e:
        return f"e-Stat 연동 중 예외 발생: {e}", "⚠️ e-Stat 연결실패"

# 3-6. Tavily 실시간 신제품·동향 및 무역(B/L) 공개 흔적 검색 함수
def fetch_tavily_data(company_name, country):
    if not TAVILY_API_KEY:
        return "Tavily API 키 미설정", [], "⚪ Tavily 미사용"

    try:
        t_client = TavilyClient(api_key=TAVILY_API_KEY)
        news_res = t_client.search(
            query=f'"{company_name}" {country} (CCTV OR security OR camera OR NVR) new product OR launch OR exhibition OR news',
            search_depth="basic",
            time_range="year",
            max_results=5,
        )
        bl_res = t_client.search(
            query=f'"{company_name}" importgenius OR panjiva OR volza OR trademo',
            search_depth="basic",
            max_results=4,
        )

        news_items = news_res.get("results", [])
        bl_items = bl_res.get("results", [])
        combined_items = news_items + bl_items

        lines = []
        if news_items:
            lines.append("- [최근 1년 신제품·전시회·동향]")
            for r in news_items:
                lines.append(f"  * {r.get('title')} ({r.get('url')})\n    요약: {r.get('content', '')[:300]}")
        if bl_items:
            lines.append("- [공개 무역(B/L) DB 검색 결과]")
            for r in bl_items:
                lines.append(f"  * {r.get('title')} ({r.get('url')})\n    요약: {r.get('content', '')[:300]}")

        if not lines:
            return "Tavily 실시간 검색 결과 없음", [], "✅ Tavily (0건)"

        return "\n".join(lines), combined_items, f"✅ Tavily (뉴스 {len(news_items)}건 / 무역 {len(bl_items)}건)"
    except Exception as e:
        return f"Tavily 연동 중 예외 발생: {e}", [], "⚠️ Tavily 연결실패"

# 4. 입력 폼 UI
with st.form("company_form"):
    col1, col2, col3 = st.columns([2, 3, 1.5])
    with col1:
        company_name = st.text_input("거래선 회사명 (필수)", placeholder="예: DRAHTEX AG 또는 Tenpo")
    with col2:
        website_url = st.text_input("홈페이지 URL (필수)", placeholder="예: https://www.example.com")
    with col3:
        country = st.text_input("국가 / 권역 (선택)", placeholder="예: 일본 또는 스위스 / 유럽")

    extra_context = st.text_area(
        "추가 참고 메모 (선택 - 인콰이어리 내용, 명함 정보, 관심 품목 등)",
        placeholder="예: 방폭/불꽃감지 카메라 또는 5M AHD, 가성비 IP 라인업 제안 검토 중",
        height=80
    )
    submitted = st.form_submit_button("🚀 기업 & 주력사업 심층 분석 시작", use_container_width=True)

# 5. 분석 실행
if submitted:
    if not company_name or not website_url:
        st.warning("회사명과 홈페이지 URL을 모두 입력해 주세요.")
        st.stop()

    domain = extract_domain(website_url)
    country_code = resolve_country_code(country)

    with st.spinner(f"'{company_name}' 홈페이지, Apollo, Hunter, 관세청 DB, 일본 e-Stat, Tavily 및 글로벌 웹 검색 교차 분석 중... (약 25~40초 소요)"):
        site_text, scrape_status = scrape_company_website(website_url)
        apollo_text, apollo_status = fetch_apollo_data(domain, company_name)
        hunter_text, hunter_status = fetch_hunter_data(domain)
        customs_text, customs_status = fetch_customs_export_data(country_code)
        estat_text, estat_status = fetch_japan_estat_trade(country_code)
        tavily_text, tavily_items, tavily_status = fetch_tavily_data(company_name, country)

        # 수집 현황 배지 출력
        st.info(f"**데이터 수집 결과:** {scrape_status}  |  {apollo_status}  |  {hunter_status}  |  {customs_status}  |  {estat_status}  |  {tavily_status}")

        prompt = f"""
당신은 산업용 CCTV 및 영상보안 전문 제조사 **WEBGATE(웹게이트)**의 20년 경력 해외영업 전략 분석가입니다.
아래 제공된 [1. 홈페이지 수집 텍스트], [2. Apollo.io 기업/인물 DB], [3. Hunter.io 실무자 이메일 DB], [4. 관세청 수출입 통계], [5. 일본 e-Stat 무역통계], [6. Tavily 실시간 뉴스·무역 DB 검색]와 **실시간 구글 웹 검색(Google Search)**을 모두 교차 검증하여, 이 회사가 실제로 CCTV·보안 품목으로 탄탄하게 수익을 내고 있는 알짜 바이어인지 정밀 진단하고 WEBGATE의 최적 공략 전략을 작성하세요.

[필수 웹 검색 수행 지침]
Google Search를 실행할 때 단순 회사 소개 검색에 그치지 말고, 반드시 아래 관점의 검색 쿼리를 조합해 실제 거래 흔적을 추적하세요:
1. 무역·선하증권(B/L) 공개 요약 페이지 추적: `"{company_name}" importgenius OR panjiva OR volza OR trademo` 형태로 검색하여 공개된 수입 선적 건수, 주요 공급사(Shipper), 취급 HS Code 이력이 있는지 확인할 것.
2. 현지 조달·인증·프로젝트 수주 이력: 해당 국가의 공공 조달 낙찰 기록, 보안·통신 인증 등록 내역, 링크드인(LinkedIn) 게시물 및 카탈로그 PDF에서 실제 유통·시공 중인 브랜드명을 추출할 것.
3. 일본 기업 분석 시(`JP`): 일본 내 CCTV/영상보안 수입 시장(HS 852589)에서의 **한국산 vs 중국산 비중·규제 동향 및 대체 수요**를 반드시 검색해 WEBGATE 진입 기회로 연결할 것.
4. 영업담당자 추가 메모 키워드 연계: 아래 메모에 적힌 품목/브랜드/담당자 키워드를 검색어에 결합할 것.

[분석 대상 기본 정보]
- 회사명: {company_name}
- 홈페이지: {website_url} (도메인: {domain})
- 국가/권역: {country if country else "미지정 (검색으로 확인)"}
- 영업담당자 추가 메모: {extra_context if extra_context else "없음"}

[1. 홈페이지 수집 텍스트]
{site_text if site_text else "직접 크롤링 실패 - Google Search 및 외부 DB를 통해 철저히 분석할 것."}

[2. Apollo.io 기업 및 조직 데이터]
{apollo_text}

[3. Hunter.io 도메인 및 실무자 이메일 데이터]
{hunter_text}

[4. 관세청 한국 -> 해당국 영상보안장비(HS 852589) 수출 통계]
{customs_text}

[5. 일본 재무성 관세국(e-Stat) 무역통계 연동 현황]
{estat_text}

[6. Tavily 실시간 뉴스·전시회 및 공개 무역(B/L) 검색 결과]
{tavily_text}

---
아래 목차에 맞춰 한국어로 명확하고 구조화된 실무 보고서를 작성하세요.
(※ 주의: 확인된 DB 수치·공개 B/L 요약과 일반 웹 검색 추정치는 반드시 출처를 구분해 표기하고, 확인되지 않은 공급사나 이메일은 절대 지어내지 마세요.)

### 1. 기업 실체 및 체급 진단 ("실속 있는 알짜 기업인가?")
- **정식 법인명 / 설립연도 / 본사 위치 / 주요 거점**
- **업태 및 조직 체급:** (보안장비 전문 디스트리뷰터, 공공/플랜트 전문 SI, 전기·통신 자재 유통상, OEM/ODM 제조사 등 구분)
- **임직원 수, 기술/영업 인력 비중 및 매출 규모 판단:** (Apollo/Hunter 직원 수·부서 구성과 웹 검색상 프로젝트/취급 규모를 종합해 단순 무재고 브로커인지, 자체 기술지원·영업망을 갖춘 탄탄한 기업인지 냉정하게 평가)

### 2. 주력 사업 현황 ("무엇을 팔아 먹고 사는 회사인가?")
- **핵심 수익원(Cash Cow) 및 비즈니스 모델**
- **CCTV·보안 품목의 사업 비중:** (전체 사업 중 영상보안이 메인인지, 부수적인 구색 품목인지 분석)
- **주요 타겟 시장(Verticals) 및 최근 영업 활성도:** (관공서, 리테일, 공장/플랜트, 에너지/태양광 등 주력 납품처 및 최근 소식·프로젝트 실적 유무)

### 3. 취급 브랜드, 수입 선적 흔적 및 경쟁 구도 분석
- **공개 무역 DB(ImportGenius/Panjiva/Volza 등) 및 조달·인증상 확인된 공급사/수입 이력:** (검색으로 확인된 선적 건수, 주요 공급 제조사, 취급 품목 요약 — 공개 데이터 미노출 시 '공개 B/L 이력 미확인'으로 명시)
- **현재 확인되는 주력 취급 브랜드:** (Hikvision, Dahua, Axis, Hanwha, Bosch, Milestone, Genetec 등)
- **포트폴리오 공백(Gap) 및 진입 기회:** (중국산 규제/NDAA 이슈, 고부가 특수 카메라 부재, 가성비 IP 라인업 보완 필요성 등)

### 4. WEBGATE 맞춤 영업 전략 및 제안 포트폴리오
- **1순위 추천 제안 라인업:** (WEBGATE 주력군인 EX-SDI, 5M AHD, 불꽃감지(Fire Detection)/열화상 카메라, NK 한국산(NDAA 대응) 라인업, 가성비 IP(Tiandy ODM), Webeye Pro/NX 솔루션 중 최적 매칭 및 선정 이유)
- **핵심 셀링 포인트(Value Proposition) & 첫 컨택 시 반드시 확인할 체크리스트 3가지**

### 5. 핵심 의사결정권자 & 실무 담당자 컨택 리스트
- Apollo.io와 Hunter.io에서 확인된 구매(Purchasing)·영업(Sales)·기술(Engineering)·경영진 명단, 직책, 이메일 주소 및 사내 이메일 패턴 정리 (발굴된 인물이 적을 경우 웹 검색으로 확인된 핵심 임원진 보완 표기)

### 6. 현지 시장 배경 (한국산 영상보안장비 수출 추이 및 경쟁국 비교)
- 관세청 수출입통계 데이터, 일본 e-Stat 무역통계 및 현지 시장 동향을 바탕으로 한 해당 국가의 한국산 보안장비 수요 흐름 요약 (일본 분석 시 한국산 vs 중국산 동향·대체 수요 포함)
"""

        try:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[{"google_search": {}}],
                    temperature=0.3
                )
            )

            st.success("✅ 심층 분석이 완료되었습니다!")

            tab1, tab2 = st.tabs(["📄 AI 심층 분석 보고서", "🔗 Tavily 수집 원본 뉴스·출처"])
            with tab1:
                st.markdown(response.text)
                st.download_button(
                    label="📥 분석 보고서 텍스트(.md) 다운로드",
                    data=response.text,
                    file_name=f"{company_name}_심층분석보고서.md",
                    mime="text/markdown"
                )
            with tab2:
                if tavily_items:
                    for item in tavily_items:
                        st.markdown(f"- **[{item.get('title')}]({item.get('url')})**")
                        st.caption(item.get("content", ""))
                else:
                    st.write("수집된 Tavily 검색 결과가 없습니다.")

        except Exception as e:
            st.error(f"분석 중 오류가 발생했습니다: {e}")
