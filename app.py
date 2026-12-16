import streamlit as st
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import re
from google import genai
from google.genai import types

# 1. 페이지 기본 설정
st.set_page_config(
    page_title="WEBGATE 해외 거래선 심층 분석기",
    page_icon="🔍",
    layout="wide"
)

st.title("🔍 WEBGATE 해외 거래선 & 시장 심층 분석기")
st.markdown("거래선의 **회사명**과 **홈페이지 URL**을 입력하면, 웹사이트 본문과 실시간 웹 검색을 결합해 **매출/기업규모, 주력사업, 취급 브랜드, WEBGATE 최적 제안 전략**을 분석합니다.")

# 2. Gemini API 클라이언트 초기화
if "GEMINI_API_KEY" not in st.secrets:
    st.error("⚠️ Streamlit Secrets에 'GEMINI_API_KEY'가 설정되어 있지 않습니다.")
    st.stop()

client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])

# 3. 홈페이지 텍스트 크롤링 함수 (메인 + 주요 서브페이지 자동 탐색)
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
        return None, "⚠️ 홈페이지 직접 접속이 차단되었거나 응답하지 않습니다. (구글 웹 검색 기반으로만 분석을 진행합니다.)"

    # 회사소개, 제품, 프로젝트 관련 서브페이지 최대 4개 추가 수집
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
    return combined[:15000], f"✅ 총 {len(visited)}개 웹페이지 텍스트 수집 완료"

# 4. 입력 폼 UI
with st.form("company_form"):
    col1, col2, col3 = st.columns([2, 3, 1.5])
    with col1:
        company_name = st.text_input("거래선 회사명 (필수)", placeholder="예: DRAHTEX AG 또는 Tenpo")
    with col2:
        website_url = st.text_input("홈페이지 URL (필수)", placeholder="예: https://www.example.com")
    with col3:
        country = st.text_input("국가 / 권역 (선택)", placeholder="예: 스위스 / 유럽")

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

    with st.spinner(f"'{company_name}' 홈페이지 스캔 및 글로벌 웹 데이터 교차 분석 중... (약 15~30초 소요)"):
        site_text, scrape_status = scrape_company_website(website_url)
        st.info(scrape_status)

        prompt = f"""
당신은 산업용 CCTV 및 영상보안 전문 제조사 **WEBGATE(웹게이트)**의 20년 경력 해외영업 전략 분석가입니다.
아래 제공된 [거래선 홈페이지 수집 텍스트]와 **실시간 구글 웹 검색(Google Search)**을 모두 활용하여 해당 기업의 실체, 매출/규모, 주력 사업 현황, 그리고 WEBGATE의 영업 공략 포인트를 정밀 분석하세요.

[분석 대상 정보]
- 회사명: {company_name}
- 홈페이지: {website_url}
- 국가/권역: {country if country else "미지정 (검색으로 확인)"}
- 영업담당자 추가 메모: {extra_context if extra_context else "없음"}

[홈페이지 수집 텍스트]
{site_text if site_text else "직접 크롤링 실패 - Google Search를 통해 공식 웹사이트 및 외부 기업 DB 정보를 철저히 검색할 것."}

---
아래 목차에 맞춰 한국어로 명확하고 구조화된 실무 보고서를 작성하세요. (추정치나 검색 출처가 불확실한 수치는 반드시 '추정' 또는 '미공개'로 명확히 구분하고, 확인된 출처가 있으면 함께 언급하세요.)

### 1. 기업 개요 및 규모·매출 추정
- **정식 명칭 / 설립연도 / 본사 위치 / 주요 거점**
- **업태 분류:** (예: 보안장비 전문 디스트리뷰터, 공공/플랜트 전문 SI, 통신·전기 자재 유통상, OEM/ODM 제조사 등)
- **임직원 수 및 연매출 규모 추정:** (웹 검색으로 확인되는 기업 DB 추정치, 자본금, 프로젝트 규모, 취급 브랜드 수 등을 종합한 현실적 규모 판단)

### 2. 주력 사업 현황 ("무엇을 팔아 먹고 사는 회사인가?")
- **핵심 수익원(Cash Cow) 및 주요 비즈니스 모델**
- **주요 취급 제품군 및 서비스 영역:** (CCTV, 출입통제, 화재/방재, 네트워크, 태양광, 산업설비 등 비중 분석)
- **주요 타겟 고객 및 납품 실적(Verticals):** (관공서, 리테일, 공장/플랜트, 주거, 교통 등)

### 3. 취급 브랜드 및 경쟁 구도 분석
- **현재 웹사이트/검색상 확인되는 취급 브랜드:** (예: Hikvision, Dahua, Axis, Hanwha, Bosch, Milestone, Genetec 등)
- **포트폴리오 공백(Gap) 및 기회 요인:** (중국산 규제/NDAA 이슈, 고부가 특수 카메라 부재, 가성비 라인업 보완 필요성 등)

### 4. WEBGATE 맞춤 영업 전략 및 제안 포트폴리오
- **1순위 추천 제안 라인업:** (WEBGATE 주력군인 EX-SDI, 5M AHD, 불꽃감지(Fire Detection)/열화상 카메라, NK 한국산(NDAA 대응) 라인업, 가성비 IP(Tiandy ODM), Webeye Pro/NX 솔루션 중 최적 매칭 및 선정 이유)
- **핵심 셀링 포인트(Value Proposition) & 예상 리스크/체크사항:** (첫 미팅 또는 회신 메일에서 반드시 짚어야 할 질문 3가지 포함)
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

            st.success("✅ 분석이 완료되었습니다!")
            st.markdown(response.text)

            # 보고서 텍스트 다운로드 버튼 제공
            st.download_button(
                label="📥 분석 보고서 텍스트(.md) 다운로드",
                data=response.text,
                file_name=f"{company_name}_기업분석보고서.md",
                mime="text/markdown"
            )

        except Exception as e:
            st.error(f"분석 중 오류가 발생했습니다: {e}")
