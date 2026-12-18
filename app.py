from datetime import datetime
from google import genai
import streamlit as st
from tavily import TavilyClient

st.set_page_config(
    page_title="WEBGATE 해외 바이어·경쟁사 기업조사기",
    page_icon="🔍",
    layout="wide",
)

st.title("🔍 해외 바이어·경쟁사 기업조사기")
st.caption(
    "Tavily 실시간 웹 검색으로 최근 신제품·동향과 홈페이지를 수집하고, Gemini AI가 영업"
    " 관점으로 요약 보고서를 작성합니다."
)


# ==========================================================
# API 키 로드 (Streamlit Secrets 기준)
# ==========================================================
def get_secret(key_name: str) -> str:
  try:
    return st.secrets.get(key_name, "")
  except Exception:
    return ""


gemini_api_key = get_secret("GEMINI_API_KEY")
tavily_api_key = get_secret("TAVILY_API_KEY")

# ==========================================================
# 사이드바: 설정 및 API 상태
# ==========================================================
with st.sidebar:
  st.header("1. API 연결 상태")
  st.write(f"- Gemini API: {'✅ 연결됨' if gemini_api_key else '❌ 미설정'}")
  st.write(f"- Tavily API: {'✅ 연결됨' if tavily_api_key else '❌ 미설정'}")

  if not gemini_api_key or not tavily_api_key:
    st.warning(
        "Streamlit Cloud의 `App settings → Secrets`에 `GEMINI_API_KEY`와"
        " `TAVILY_API_KEY`가 등록되어 있는지 확인해 주세요."
    )

  st.divider()
  st.header("2. 조사 옵션")
  time_range = st.selectbox(
      "최신 동향 검색 범위",
      options=[("최근 1년", "year"), ("최근 6개월", "month"), ("전체 기간", None)],
      format_func=lambda x: x[0],
      index=0,
  )[1]
  search_depth = st.radio(
      "검색 깊이",
      ["basic", "advanced"],
      index=0,
      help="basic(1크레딧, 빠름) / advanced(2크레딧, 더 정밀함)",
  )
  extra_keywords = st.text_input(
      "추가 관심 키워드 (선택)",
      value="CCTV, NVR, IP camera, security, distributor, OEM, exhibition",
      help="기업명과 함께 검색할 업종/제품 키워드",
  )


# ==========================================================
# Tavily 실시간 정보 수집 함수
# ==========================================================
def collect_company_intel(
    company: str,
    country: str,
    website: str,
    keywords: str,
    t_range,
    depth: str,
):
  client = TavilyClient(api_key=tavily_api_key)

  # 1) 신제품·전시회·최신 동향 검색
  kw_part = f"({keywords})" if keywords.strip() else ""
  query_news = f'"{company}" {country} {kw_part} new product OR launch OR news'
  news_params = {
      "query": query_news,
      "search_depth": depth,
      "max_results": 6,
  }
  if t_range:
    news_params["time_range"] = t_range
  news_res = client.search(**news_params)

  # 2) 기업 개요·취급 품목·유통망 검색
  query_profile = (
      f'"{company}" {country} company profile products distributor'
      " headquarters"
  )
  profile_res = client.search(
      query=query_profile,
      search_depth="basic",
      max_results=4,
  )

  # 3) 공식 홈페이지 URL이 입력된 경우 본문 직접 추출
  extracted_text = ""
  if website.strip():
    try:
      ext = client.extract(urls=[website.strip()])
      if ext.get("results"):
        extracted_text = ext["results"][0].get("raw_content", "")[:5000]
    except Exception as e:
      extracted_text = f"(홈페이지 본문 추출 실패: {e})"

  return (
      news_res.get("results", []),
      profile_res.get("results", []),
      extracted_text,
  )


# ==========================================================
# Gemini 보고서 생성 함수 (최신 google-genai SDK)
# ==========================================================
def generate_report(
    company: str,
    country: str,
    website: str,
    news_items: list,
    profile_items: list,
    site_text: str,
) -> str:
  client = genai.Client(api_key=gemini_api_key)

  news_block = (
      "\n".join([
          f"- 제목: {r.get('title')}\n  URL: {r.get('url')}\n  내용:"
          f" {r.get('content')}"
          for r in news_items
      ])
      or "검색된 최신 뉴스 없음"
  )

  profile_block = (
      "\n".join([
          f"- 제목: {r.get('title')}\n  URL: {r.get('url')}\n  내용:"
          f" {r.get('content')}"
          for r in profile_items
      ])
      or "검색된 기업 개요 없음"
  )

  site_block = site_text if site_text else "입력된 홈페이지 URL 없음"

  prompt = f"""
당신은 산업용 CCTV·영상보안 장비 제조사(WEBGATE)의 해외영업·사업개발 전문가입니다.
아래 실시간 웹 검색 자료를 바탕으로 대상 기업에 대한 B2B 영업용 기업조사 보고서를 한국어로 작성해 주세요.
확인되지 않은 내용은 추측하지 말고 '확인 불가'로 표기하며, 중요한 수치나 뉴스는 출처 URL을 함께 언급하세요.

[조사 대상]
- 기업명: {company}
- 국가/지역: {country or '미지정'}
- 공식 홈페이지: {website or '미입력'}

[수집 데이터 1: 기업 개요 및 유통 정보]
{profile_block}

[수집 데이터 2: 신제품·전시회·최신 동향]
{news_block}

[수집 데이터 3: 공식 홈페이지 본문 추출]
{site_block}

[보고서 작성 양식]
1. **기업 핵심 요약**: 설립 배경, 본사 위치, 사업 모델(제조사/유통사/SI 등), 주요 시장
2. **주력 취급 제품군**: CCTV/IP 카메라, NVR/DVR, 알람·보안솔루션 등 확인된 라인업
3. **최신 동향 및 신제품·전시회 이력**: 최근 출시 제품, 파트너십, 전시회 참가, 주요 이슈 (날짜·출처 포함)
4. **WEBGATE 영업 접근 포인트**:
   - OEM/ODM 또는 총판(Distributor) 제안 가능성
   - 차별화 포인트(한국산, EX-SDI/5MP AHD/불꽃감지, EU CRA/NIS2/사이버보안 대응 등) 중 접목할 만한 요소
5. **추가 확인 필요 사항**: 첫 컨택 이메일이나 미팅 전 추가로 물어볼 핵심 질문 3가지
"""

  response = client.models.generate_content(
      model="gemini-3.5-flash-lite",
      contents=prompt,
  )
  return response.text


# ==========================================================
# 메인 입력 화면
# ==========================================================
col1, col2, col3 = st.columns([2, 1, 2])
with col1:
  company_name = st.text_input(
      "기업명 (영문/현지명 권장)", placeholder="예: Takex, DX Antenna, Elecom"
  )
with col2:
  country_name = st.text_input("국가 (선택)", placeholder="예: Japan, USA, Germany")
with col3:
  website_url = st.text_input(
      "공식 홈페이지 URL (선택)", placeholder="예: https://www.takex-eng.co.jp"
  )

if st.button(
    "🚀 실시간 기업조사 실행", type="primary", use_container_width=True
):
  if not company_name.strip():
    st.warning("조사할 기업명을 입력해 주세요.")
    st.stop()
  if not gemini_api_key or not tavily_api_key:
    st.error(
        "사이드바에서 `GEMINI_API_KEY`와 `TAVILY_API_KEY` 연결 상태를 먼저 확인해 주세요."
    )
    st.stop()

  with st.spinner(
      f"'{company_name}'의 최신 동향·신제품을 검색하고 보고서를 작성 중입니다..."
  ):
    try:
      news_list, profile_list, site_raw = collect_company_intel(
          company=company_name.strip(),
          country=country_name.strip(),
          website=website_url.strip(),
          keywords=extra_keywords,
          t_range=time_range,
          depth=search_depth,
      )
      report_md = generate_report(
          company=company_name.strip(),
          country=country_name.strip(),
          website=website_url.strip(),
          news_items=news_list,
          profile_items=profile_list,
          site_text=site_raw,
      )

      tab1, tab2 = st.tabs(["📄 AI 기업조사 보고서", "🔗 수집된 원본 뉴스·출처"])
      with tab1:
        st.markdown(report_md)
        st.download_button(
            label="📥 보고서 마크다운(.md) 다운로드",
            data=report_md,
            file_name=(
                f"기업조사_{company_name.strip().replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.md"
            ),
            mime="text/markdown",
        )
      with tab2:
        st.subheader("최신 동향·신제품 검색 결과")
        for r in news_list:
          st.markdown(f"- **[{r.get('title')}]({r.get('url')})**")
          st.caption(r.get("content", ""))
        st.subheader("기업 개요 검색 결과")
        for r in profile_list:
          st.markdown(f"- **[{r.get('title')}]({r.get('url')})**")
          st.caption(r.get("content", ""))
    except Exception as e:
      st.error(f"조사 중 오류가 발생했습니다: {e}")
