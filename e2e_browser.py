# 실행: pip install playwright && playwright install chromium && python tests/e2e_browser.py
# (pytest 자동 실행 대상 아님: 파일 이름이 test_로 시작하지 않음)
"""실제 브라우저 E2E: 점검 2회 → 기록 내려받기 → 새 세션 → 불러오기 → 복원 확인 + 잘못된 파일 거절."""
import json, os, subprocess, sys, tempfile, time
TMP = tempfile.gettempdir()
from playwright.sync_api import sync_playwright
WRONG="㉠은 탐관오리, ㉡은 평민, ㉢은 권력자에 대응된다. 가)에는 조선 후기의 부당한 모습이 담겨 있다."
MODEL="㉠은 탐관오리들, ㉡은 백성들, ㉢은 권력자들에 대응된다. 이처럼 가)에는 탐관오리들이 힘없는 백성들을 괴롭히고 권력자들에게 아첨하던 조선 후기의 사회문화적 배경이 반영되어 있다."
srv=subprocess.Popen([sys.executable,"-m","streamlit","run","app.py","--server.headless","true","--server.port","8595"],cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent),stdout=open(os.path.join(TMP,"e2e.log"),"w",encoding="utf-8"),stderr=subprocess.STDOUT)
time.sleep(7); results={}
def check(name, cond): results[name]=bool(cond); print(("통과 " if cond else "실패 ")+name)
try:
  with sync_playwright() as p:
    b=p.chromium.launch()
    ctx=b.new_context(viewport={"width":1440,"height":2400}, accept_downloads=True); pg=ctx.new_page(); errs=[]
    pg.on("console",lambda m: m.type=="error" and errs.append(m.text))
    pg.goto("http://localhost:8595/"); pg.get_by_role("button",name="시작하기").click(); pg.wait_for_selector("textarea")
    ta=pg.locator("textarea").first
    ta.fill(WRONG); pg.keyboard.press("Tab"); time.sleep(.8); pg.get_by_role("button",name="점검하기").click(); time.sleep(2.5)
    check("1차 점검 결과 표시", pg.get_by_text("1번째 점검").count()>0)
    ta.fill(MODEL); pg.keyboard.press("Tab"); time.sleep(1.5)
    check("고친 뒤 이전 결과 경고", pg.get_by_text("고치기 전 답안").count()>0)
    pg.get_by_role("button",name="다시 점검하기").click(); time.sleep(2.5)
    check("2차 점검", pg.get_by_text("2번째 점검").count()>0)
    pg.get_by_role("button",name="처음으로").click(); time.sleep(2)
    with pg.expect_download() as d: pg.get_by_role("button",name="기록 파일 내려받기").click()
    path=os.path.join(TMP,"record.json"); d.value.save_as(path); data=json.load(open(path,encoding="utf-8"))
    check("기록 파일 내려받기", data["app"]=="seonsul-formative" and len(data["progress"]["sasol-1"]["attempts"])==2)
    check("기록 파일에 이름 정보 없음", set(data)=={"app","version","saved_at","progress"})
    check("화면 오류 없음(1세션)", not errs)
    ctx.close()

    # 새 세션(새로고침과 같음): 기록이 비어 있어야 하고, 파일로 복원되어야 함
    ctx2=b.new_context(viewport={"width":1440,"height":2400}); pg2=ctx2.new_page()
    pg2.goto("http://localhost:8595/"); pg2.wait_for_selector("text=시작하기", timeout=20000)
    check("새 세션은 기록 없음", pg2.get_by_text("5단계 중 0단계 완료").count()>0)
    bad=os.path.join(TMP,"bad.json"); open(bad,"w",encoding="utf-8").write('{"app":"other"}')
    pg2.locator("input[type=file]").set_input_files(bad); time.sleep(3)
    check("다른 파일 거절 안내", pg2.get_by_text("이 웹앱에서 내려받은 학습 기록 파일이 아니에요").count()>0)
    pg2.locator("input[type=file]").set_input_files(path); time.sleep(3)
    check("기록 불러오기 안내", pg2.get_by_text("학습 기록을 불러왔어요").count()>0)
    check("진행률 복원", pg2.get_by_text("5단계 중 4단계 완료").count()>0)
    pg2.get_by_role("button",name="이어 하기").click(); pg2.wait_for_selector("textarea"); time.sleep(1.5)
    check("답안 복원", pg2.locator("textarea").first.input_value()==MODEL)
    check("점검 횟수 복원", pg2.get_by_text("2번째 점검").count()>0)
    pg2.screenshot(path=os.path.join(TMP,"e2e_restored.png"))
    ctx2.close(); b.close()
finally:
  srv.terminate()
print(f"E2E {sum(results.values())}/{len(results)} 통과")
