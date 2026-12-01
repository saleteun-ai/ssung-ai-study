"""고쳐 쓰는 서·논술형 — 학생용 형성평가 웹앱.

학습 흐름: 자료 확인 → 답안 작성 → 점검 → 수정 → 성찰 (→ 모범 답안 비교, 취약 개념 복습)
- 문항 데이터: data.py / 점검 로직: grading.py / 학습 기록 파일: record.py
- 답안은 서버에 저장하지 않는다. 세션 안에서만 쓰고, 원하면 학생이 기록 파일을 내려받는다.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

import streamlit as st

import grading as g
import record as rec

BASE = Path(__file__).parent
ICON_PATH = BASE / "assets" / "icon.png"

st.set_page_config(page_title="고쳐 쓰는 서·논술형", page_icon=str(ICON_PATH) if ICON_PATH.exists() else None,
                   layout="wide", initial_sidebar_state="collapsed")

# ── 문항 데이터 불러오기 (파일 누락·문법 오류 대비) ───────────────────
try:
    from data import QUESTION_SETS
    DATA_ERROR = None
except Exception as exc:  # data.py가 없거나 문법이 틀린 경우
    QUESTION_SETS, DATA_ERROR = [], f"{type(exc).__name__}: {exc}"

QUESTIONS: dict[str, dict] = {}
SET_OF: dict[str, dict] = {}
VALIDATION_ERRORS: list[str] = []
if not DATA_ERROR:
    for s in QUESTION_SETS if isinstance(QUESTION_SETS, list) else []:
        for q in s.get("questions", []):
            errs = g.validate_question(q)
            if errs:
                VALIDATION_ERRORS += errs
                continue
            if q["id"] in QUESTIONS:
                VALIDATION_ERRORS.append(f"문항 id '{q['id']}'가 겹쳐요.")
                continue
            QUESTIONS[q["id"]] = q
            SET_OF[q["id"]] = s

STEP_NAMES = ["자료 확인", "답안 작성", "점검", "수정", "성찰"]

# ── 아이콘(인라인 SVG)과 상태 배지 ─────────────────────────────
_SVG = {
    "met": '<path d="M5 12l5 5 9-10"/>',
    "todo": '<path d="M12 8v5M12 17h.01M10.3 3.9 2 18a2 2 0 0 0 1.7 3h16.6a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    "review": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "self": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "idle": '<circle cx="12" cy="12" r="8"/>',
    "draft": '<path d="M4 20h4L19 9l-4-4L4 16v4z"/>',
    "done": '<path d="M5 12l5 5 9-10"/><circle cx="12" cy="12" r="10"/>',
}
CLS = {g.MET: "met", g.NOT_MET: "todo", g.REVIEW: "review", g.SELF: "self",
       "작성 전": "idle", "작성 중": "draft", "제출 완료": "done", "조건 충족": "met"}


def icon(kind: str) -> str:
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_SVG[kind]}</svg>')


def badge(status: str, label: str | None = None) -> str:
    kind = CLS.get(status, "idle")
    return f'<span class="badge b-{kind}">{icon(kind)}{html.escape(label or status)}</span>'


def achievement_code(q: dict) -> str:
    m = re.match(r"\s*(\[[^\]]+\])", q.get("achievement", ""))
    return m.group(1) if m else "문항"


def md(s: str) -> None:
    st.markdown(s, unsafe_allow_html=True)


def esc(s) -> str:
    return html.escape(str(s))


# ── 세션 상태 ────────────────────────────────────────────────
def init_state() -> None:
    ss = st.session_state
    ss.setdefault("page", "home")
    ss.setdefault("current", None)
    ss.setdefault("progress", {})
    ss.setdefault("hints", {})
    ss.setdefault("flash", None)
    ss.setdefault("drafts", {})  # 화면을 옮겨도 쓰던 답안이 사라지지 않도록 따로 보관
    qp = st.query_params.get("q")
    if qp in QUESTIONS and not ss.get("_opened_from_link"):
        ss["_opened_from_link"] = True
        go("question", qp)


def go(page: str, qid: str | None = None) -> None:
    st.session_state.page = page
    if qid:
        st.session_state.current = qid


def prog(qid: str) -> dict:
    return st.session_state.progress.setdefault(qid, rec.new_progress())


def akey(qid: str) -> str:
    return f"answer::{qid}"


def current_text(qid: str) -> str:
    p = prog(qid)
    if qid in st.session_state.drafts:
        return g.clean_text(st.session_state.drafts[qid])
    return p["attempts"][-1]["text"] if p["attempts"] else ""


def last_result(q: dict):
    p = prog(q["id"])
    return g.grade(q, p["attempts"][-1]["text"]) if p["attempts"] else None


def is_revised(p: dict) -> bool:
    a = p["attempts"]
    return len(a) >= 2 and a[-1]["hash"] != a[0]["hash"]


def steps_done(q: dict) -> list[bool]:
    p = prog(q["id"])
    has_text = bool(current_text(q["id"]).strip())
    return [p["read"] or has_text or bool(p["attempts"]), has_text or bool(p["attempts"]),
            len(p["attempts"]) >= 1, is_revised(p), p["reflection"] is not None]


def reflection_open(q: dict) -> bool:
    p = prog(q["id"])
    if not p["attempts"]:
        return False
    counts = last_result(q).counts()
    return len(p["attempts"]) >= 2 or counts[g.NOT_MET] == 0


def model_open(q: dict) -> bool:
    p = prog(q["id"])
    if p["reflection"] is None or not p["attempts"]:
        return False
    counts = last_result(q).counts()
    return len(p["attempts"]) >= q.get("model_unlock_attempts", 2) or (counts[g.NOT_MET] == 0 and counts[g.REVIEW] == 0)


def answer_state(q: dict) -> str:
    p = prog(q["id"])
    text = current_text(q["id"])
    if not text.strip():
        return "작성 전"
    if not p["attempts"] or p["attempts"][-1]["hash"] != g.text_hash(text):
        return "작성 중"
    return "제출 완료"


def result_label(q: dict) -> tuple[str, str] | None:
    r = last_result(q)
    if not r:
        return None
    c = r.counts()
    if c[g.NOT_MET]:
        return g.NOT_MET, f"보완 필요 {c[g.NOT_MET]}"
    if c[g.REVIEW]:
        return g.REVIEW, f"추가 확인 {c[g.REVIEW]}"
    return "조건 충족", "자동 점검 조건 충족"


# ── 공통 화면 조각 ───────────────────────────────────────────
def load_css() -> None:
    try:
        css = (BASE / "assets" / "style.css").read_text(encoding="utf-8")
    except OSError:
        return  # 디자인 파일이 없어도 기본 모양으로 동작
    md(f"<style>{css}</style>")


def topbar(crumb: str = "") -> None:
    with st.container(key="topnav"):
        c1, c2, c3 = st.columns([6, 1.3, 1.3], vertical_alignment="center", gap="small")
        with c1:
            md(f'<div class="topbar"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#1D4ED8" '
               f'stroke-width="2" aria-hidden="true"><path d="M4 20h16M6 16l9-9 3 3-9 9H6v-3z"/></svg>'
               f'<span>고쳐 쓰는 서·논술형</span>'
               f'{"<span class=crumb>/ " + esc(crumb) + "</span>" if crumb else ""}</div>')
        with c2:
            if st.button("처음으로", key="nav_home", use_container_width=True):
                go("home")
                st.rerun()
        with c3:
            if st.button("학습 기록", key="nav_record", use_container_width=True):
                go("record")
                st.rerun()


def stepper(q: dict) -> None:
    done = steps_done(q)
    now = next((i for i, d in enumerate(done) if not d), None)
    items = []
    for i, name in enumerate(STEP_NAMES):
        if done[i]:
            items.append(f'<li class="done">{icon("met")}<span>{i + 1} {name}</span><span class="sr">완료</span></li>')
        elif i == now:
            items.append(f'<li class="now" aria-current="step">{i + 1} {name}</li>')
        else:
            items.append(f'<li>{i + 1} {name}</li>')
    md(f'<ol class="stepper" aria-label="학습 단계">{"".join(items)}</ol>'
       '<style>.stepper .sr{position:absolute;left:-9999px}.stepper svg{width:15px;height:15px;color:#0F5132}</style>')


def flash() -> None:
    f = st.session_state.pop("flash", None)
    if f:
        kind, msg = f
        {"warn": st.warning, "info": st.info, "ok": st.success, "err": st.error}[kind](msg)


def render_material(m: dict) -> str:
    if m.get("kind") == "poem":
        lines = []
        for line in m.get("lines", []):
            s = esc(line)
            for word, sym in (m.get("marks") or {}).items():
                s = s.replace(esc(word), f"<mark><b>{esc(sym)}</b>{esc(word)}</mark>", 1)
            lines.append(s)
        src = f'<div class="source">{esc(m["source"])}</div>' if m.get("source") else ""
        return f'<div class="material">{"<br>".join(lines)}{src}</div>'
    if m.get("kind") == "dialogue":
        rows = "".join(f"<dt>{esc(who)}</dt><dd>{esc(say)}</dd>" for who, say in m.get("turns", []))
        return f'<dl class="dialogue">{rows}</dl>'
    return f'<div class="material">{esc(m.get("text", "")).replace(chr(10), "<br>")}</div>'


# ════════════════════════════════════════════════════════════
# 화면 1: 홈 (세트 선택, 진행률)
# ════════════════════════════════════════════════════════════
def page_home() -> None:
    topbar()
    st.markdown("## 서·논술형 답안 고쳐 쓰기")
    md('<p class="muted">점수를 매기는 곳이 아니에요. 조건을 점검하고 스스로 고쳐 쓰면서 생각을 다듬는 곳이에요.</p>')
    flash()
    for s in QUESTION_SETS:
        # 검증을 통과해 등록된 문항만 보여 준다(id가 겹친 문항 등은 제외)
        qs = [q for q in s.get("questions", []) if QUESTIONS.get(q.get("id")) is q]
        if not qs:
            continue
        st.markdown(f"#### {esc(s.get('title', '문항 세트'))}")
        if s.get("description"):
            md(f'<p class="muted">{esc(s["description"])}</p>')
        for q in qs:
            with st.container(border=True):
                c1, c2 = st.columns([4, 1.3], vertical_alignment="center")
                done = steps_done(q)
                with c1:
                    lab = result_label(q)
                    state = answer_state(q)
                    md(f'<span class="tag">{esc(achievement_code(q))}</span>{badge(state)} '
                       f'{badge(lab[0], lab[1]) if lab else ""}')
                    st.markdown(f"**{esc(q['title'])}**")
                    st.progress(sum(done) / len(done), text=f"5단계 중 {sum(done)}단계 완료")
                with c2:
                    label = "시작하기" if not any(done) else "이어 하기"
                    if st.button(label, key=f"open_{q['id']}", type="primary", use_container_width=True):
                        go("question", q["id"])
                        st.rerun()
    st.divider()
    record_tools()


# ════════════════════════════════════════════════════════════
# 화면 2: 문항 (자료 확인 → 작성 → 점검 → 수정 → 성찰)
# ════════════════════════════════════════════════════════════
def page_question(q: dict) -> None:
    topbar(SET_OF[q["id"]].get("title", ""))
    stepper(q)
    flash()
    p = prog(q["id"])
    left, right = st.columns([1, 1.25], gap="large")

    with left:
        with st.container(border=True):
            st.markdown("##### 제시 자료 〈보기〉")
            mats = q["materials"]
            tabs = st.tabs([m.get("label", f"자료 {i + 1}") for i, m in enumerate(mats)])
            for tab, m in zip(tabs, mats):
                with tab:
                    md(render_material(m))
            p["read"] = st.checkbox("자료를 끝까지 읽었어요", value=p["read"], key=f"read::{q['id']}")

    with right:
        with st.container(border=True):
            md(f'<span class="tag">발문</span><span class="muted">{esc(q.get("achievement", ""))}</span>')
            st.markdown(f"**{esc(q['prompt'])}**")
            r = last_result(q)
            by_el = {e.id: e for e in r.elements} if r else {}
            md('<p class="muted" style="margin:10px 0 6px">작성 조건' + (" · 지난 점검 결과" if r else "") + "</p>")
            for i, c in enumerate(q["conditions"], 1):
                el = by_el.get(c.get("element"))
                b = badge(el.status) if el else ""
                kind = CLS.get(el.status, "") if el else ""
                md(f'<div class="cond {kind}">{b}<span>{i}. {esc(c["text"])}</span></div>')
            if q.get("show_rubric"):
                with st.expander("평가 기준 보기"):
                    for el in q["elements"]:
                        st.markdown(f"**{esc(el['name'])}**")
                        for lv, desc in el.get("rubric", []):
                            st.markdown(f"- {esc(lv)}: {esc(desc)}")

        with st.container(border=True):
            state = answer_state(q)
            c1, c2 = st.columns([3, 2], vertical_alignment="center")
            c1.markdown("##### 내 답안")
            with c2:
                md(f'<div style="text-align:right">{badge(state)}</div>')
            if akey(q["id"]) not in st.session_state:
                st.session_state[akey(q["id"])] = current_text(q["id"])
            text = st.text_area("내 답안", key=akey(q["id"]), height=200, max_chars=g.MAX_ANSWER_CHARS,
                                label_visibility="collapsed",
                                placeholder="여기에 답안을 쓰세요. 다 쓴 뒤 '점검하기'를 누르세요.")
            st.session_state.drafts[q["id"]] = text
            md(f'<p class="muted">{g.count_chars(text)}자 · {esc(q.get("input_help", ""))}</p>')
            label = "점검하기" if not p["attempts"] else "다시 점검하기"
            if st.button(label, type="primary", use_container_width=True, key=f"check::{q['id']}"):
                do_check(q, text)
                st.rerun()
            hints_panel(q)

        results_panel(q, text)
        reflection_panel(q)
        reset_box("이 문항 처음부터 다시 하기", f"rc::{q['id']}", "이 문항 초기화", reset_question, (q["id"],))


def reset_question(qid: str) -> None:
    """한 문항의 답안·점검 기록·성찰·도움말 단계를 모두 지운다 (버튼 콜백)."""
    ss = st.session_state
    ss.progress[qid] = rec.new_progress()
    ss.drafts.pop(qid, None)
    for k in list(ss.keys()):
        if k == akey(qid) or str(k).startswith((f"self::{qid}::", f"read::{qid}", f"rc::{qid}")):
            try:
                del ss[k]
            except KeyError:  # 화면에서 이미 사라진 위젯 값(Streamlit 버전에 따라 다름)
                pass
    for k in [k for k in ss.hints if k.startswith(f"{qid}:")]:
        del ss.hints[k]
    ss.flash = ("ok", "이 문항을 처음 상태로 되돌렸어요.")


def reset_all() -> None:
    for qid in list(QUESTIONS):
        reset_question(qid)
    st.session_state.pop("rc_all", None)
    st.session_state.flash = ("ok", "모든 학습 기록을 지웠어요.")


def reset_box(label: str, confirm_key: str, button: str, on_click, args=()) -> None:
    with st.expander(label):
        md('<p class="muted">점검 기록과 성찰이 모두 지워지고 되돌릴 수 없어요. '
           '필요하면 먼저 학습 기록 파일을 내려받으세요.</p>')
        ok = st.checkbox("지워지는 것을 확인했어요", key=confirm_key)
        st.button(button, disabled=not ok, on_click=on_click, args=args, key=f"btn_{confirm_key}")


def do_check(q: dict, text: str) -> None:
    p = prog(q["id"])
    text = g.clean_text(text)
    if not text.strip():
        st.session_state.flash = ("warn", "답안을 먼저 써 주세요.")
        return
    if p["attempts"] and p["attempts"][-1]["hash"] == g.text_hash(text):
        st.session_state.flash = ("info", "지난번과 같은 답안이에요. 점검 결과를 보고 고친 뒤 다시 점검해 보세요.")
        return
    try:
        p["attempts"].append(rec.make_attempt(q, text))
        p["attempts"] = p["attempts"][-rec.MAX_ATTEMPTS:]
    except Exception:  # 예상하지 못한 입력으로 점검이 실패해도 앱이 멈추지 않게
        st.session_state.flash = ("err", "점검하는 중에 문제가 생겼어요. 답안을 조금 고친 뒤 다시 눌러 주세요.")
        return
    n = len(p["attempts"])
    st.session_state.flash = ("ok", f"{n}번째 점검을 마쳤어요. 아래 결과를 확인하세요.")


def hints_panel(q: dict) -> None:
    with st.expander("생각 도움말 (단계별로 열어 보세요)"):
        for el in q["elements"]:
            hints = el.get("hints") or []
            if not hints:
                continue
            k = f"{q['id']}:{el['id']}"
            level = st.session_state.hints.get(k, 0)
            st.markdown(f"**{esc(el['name'])}** <span class='muted'>{level} / {len(hints)}단계</span>",
                        unsafe_allow_html=True)
            for i in range(level):
                st.markdown(f"{i + 1}단계 · {esc(hints[i])}")
            if level < len(hints):
                if st.button(f"{level + 1}단계 도움말 보기", key=f"hint::{k}"):
                    st.session_state.hints[k] = level + 1
                    st.rerun()


def results_panel(q: dict, text: str) -> None:
    p = prog(q["id"])
    if not p["attempts"]:
        return
    last = p["attempts"][-1]
    r = g.grade(q, last["text"])
    stale = g.text_hash(text) != last["hash"]
    with st.container(border=True):
        st.markdown(f"##### 평가요소별 점검 <span class='muted'>· {len(p['attempts'])}번째 점검</span>",
                    unsafe_allow_html=True)
        if stale:
            st.warning("답안을 고쳤어요. 아래 결과는 **고치기 전 답안**의 결과예요. 고친 답안을 확인하려면 '다시 점검하기'를 누르세요.")
            with st.expander("고치기 전 답안의 점검 결과 보기"):
                result_body(q, r, len(p["attempts"]))
        else:
            if len(p["attempts"]) >= 2:
                before = p["attempts"][-2]["statuses"]
                fixed = sum(1 for k, v in last["statuses"].items() if ":" in k and v == g.MET and before.get(k) != g.MET)
                if fixed:
                    st.success(f"지난번보다 알맞게 짝지은 대상이 {fixed}개 늘었어요.")
            result_body(q, r, len(p["attempts"]))


def result_body(q: dict, r: g.GradeResult, n: int) -> None:
    md('<p class="muted">점수가 아니라 고쳐 쓸 곳을 알려 줘요. '
       '이 웹앱은 AI를 쓰지 않고 낱말과 문장 짜임으로만 점검하므로, 뜻이 맞는지는 스스로 한 번 더 확인하세요.</p>')
    for el in r.elements:
        st.markdown(f"**{esc(el.name)}** &nbsp; {badge(el.status)}", unsafe_allow_html=True)
        if el.method == "matching":
            cols = st.columns(len(el.items))
            for col, it in zip(cols, el.items):
                with col:
                    kind = CLS[it.status]
                    ans = esc(it.answer) if it.answer and it.status != g.NOT_MET else ("—" if not it.answer else esc(it.answer))
                    md(f'<div class="pair {kind}"><div class="sym">{esc(it.symbol)} {esc(it.word)}</div>'
                       f'<div class="ans">→ {ans}</div>{badge(it.status)}'
                       f'<div class="msg">{esc(it.message)}</div>'
                       + "".join(f'<div class="msg muted">{esc(n_)}</div>' for n_ in it.notes) + "</div>")
        elif el.method == "self_check":
            st.write(el.message)
            for cp in el.checkpoints:
                with st.container(border=True):
                    st.markdown(f"**{esc(cp.label)}** · {esc(cp.question)}")
                    if cp.clue_found:
                        md('<p class="muted">참고: 관련 표현(' + ", ".join(f"‘{esc(c)}’" for c in cp.clue_found)
                           + ")이 보여요. 표현이 있다고 조건을 채운 것은 아니에요.</p>")
                    else:
                        md('<p class="muted">참고: 미리 정한 관련 표현은 보이지 않아요. 다른 말로 썼을 수 있으니 직접 확인하세요.</p>')
                    st.checkbox("내 글에서 확인했어요", key=f"self::{q['id']}::{n}::{el.id}::{cp.key}")
            for note in el.notes:
                if "AI를 쓰지 않고" not in note:
                    st.caption(note)
        else:
            st.write(el.message)


def reflection_panel(q: dict) -> None:
    p = prog(q["id"])
    if not p["attempts"]:
        return
    with st.container(border=True):
        st.markdown("##### 성찰")
        if not reflection_open(q):
            md('<p class="muted">점검 결과를 보고 답안을 고친 뒤 다시 점검하면 성찰 단계가 열려요.</p>')
            return
        if p["reflection"] is None:
            with st.form(f"reflect::{q['id']}"):
                answers = {}
                for item in q.get("reflection", []):
                    mark = "" if item.get("required") else " (선택)"
                    answers[item["key"]] = st.text_area(item["question"] + mark, height=80, max_chars=1000)
                conf = st.radio("지금 내 답안에 얼마나 자신 있나요?", q.get("confidence_options", []), index=None)
                if st.form_submit_button("성찰 마치기", type="primary"):
                    missing = [it["question"] for it in q.get("reflection", [])
                               if it.get("required") and len(answers[it["key"]].strip()) < 5]
                    if missing or conf is None:
                        st.warning("꼭 답해야 하는 질문에 다섯 글자 이상 쓰고, 자신감도 골라 주세요.")
                    else:
                        p["reflection"] = {**{k: g.clean_text(v) for k, v in answers.items()}, "confidence": conf}
                        st.session_state.flash = ("ok", "성찰을 마쳤어요.")
                        st.rerun()
        else:
            md(badge("제출 완료", "성찰 완료") + f' <span class="muted">자신감: {esc(p["reflection"].get("confidence", ""))}</span>')
        if model_open(q):
            if st.button("모범 답안과 비교하기", type="primary", key=f"cmp::{q['id']}", use_container_width=True):
                go("compare", q["id"])
                st.rerun()
        elif p["reflection"] is not None:
            need = q.get("model_unlock_attempts", 2)
            md(f'<p class="muted">모범 답안은 {need}번 이상 점검하면 열려요. 한 번 더 고쳐 쓰고 점검해 보세요.</p>')


# ════════════════════════════════════════════════════════════
# 화면 3: 모범 답안 비교 · 취약 개념 복습
# ════════════════════════════════════════════════════════════
def page_compare(q: dict) -> None:
    topbar("모범 답안 비교")
    if not model_open(q):
        st.info("모범 답안은 점검과 성찰을 마친 뒤에 열려요.")
        if st.button("문항으로 돌아가기"):
            go("question", q["id"])
            st.rerun()
        return
    p = prog(q["id"])
    last = p["attempts"][-1]
    r = g.grade(q, last["text"])
    st.markdown(f"### {esc(q['title'])}")
    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown(f"**내 최종 답안** <span class='muted'>· {len(p['attempts'])}번 점검</span>", unsafe_allow_html=True)
        md(f'<div class="answer-box">{esc(last["text"])}</div>')
    with c2:
        st.markdown("**모범 답안**")
        md(f'<div class="answer-box model">{esc(q["model_answer"])}</div>')

    st.markdown("#### 평가요소별로 비교하기")
    for el in r.elements:
        with st.container(border=True):
            st.markdown(f"**{esc(el.name)}** &nbsp; {badge(el.status, '내 답안: ' + el.status)}", unsafe_allow_html=True)
            pt = (q.get("model_points") or {}).get(el.id)
            if pt:
                st.write(f"모범 답안은 {pt}")
            if el.items:
                md(" ".join(badge(it.status, f"{it.symbol} → {it.answer or '없음'}") for it in el.items))

    if q.get("accepted_answers"):
        with st.expander("같은 뜻을 다르게 쓴 좋은 답안"):
            for a in q["accepted_answers"]:
                md(f'<div class="answer-box" style="margin-bottom:8px">{esc(a)}</div>')

    st.markdown("#### 취약 개념 복습")
    ids: list[str] = []
    for a in p["attempts"]:
        for f in a.get("feedback_ids", []):
            if f not in ids:
                ids.append(f)
    concepts = q.get("concepts", {})
    mine = [i for i in ids if i in concepts]
    base = [i for i in q.get("base_concepts", []) if i not in mine and i in concepts]
    if mine:
        md('<p class="muted">점검하는 동안 다시 생각해 보라는 안내를 받았던 개념이에요.</p>')
    for cid in mine + base:
        c = concepts[cid]
        with st.container(border=True):
            tag = "내가 헷갈린 개념" if cid in mine else "함께 보면 좋은 개념"
            md(f'<span class="tag">{tag}</span> <b>{esc(c["title"])}</b>')
            st.write(c["body"])
    if st.button("문항으로 돌아가기", key="back_q"):
        go("question", q["id"])
        st.rerun()


# ════════════════════════════════════════════════════════════
# 화면 4: 학습 기록
# ════════════════════════════════════════════════════════════
SHORT = {g.MET: "충족", g.NOT_MET: "보완", g.REVIEW: "확인", g.SELF: "스스로"}


def page_record() -> None:
    topbar("학습 기록")
    st.markdown("### 학습 기록")
    flash()
    any_rec = False
    for qid, q in QUESTIONS.items():
        p = prog(qid)
        if not p["attempts"]:
            continue
        any_rec = True
        with st.container(border=True):
            st.markdown(f"**{esc(q['title'])}**")
            head = ["회차", "시각"]
            keys = []
            for el in q["elements"]:
                if el["method"] == "matching":
                    for it in el["items"]:
                        head.append(it["symbol"])
                        keys.append(f"{el['id']}:{it['key']}")
                else:
                    head.append(el["name"][:8])
                    keys.append(el["id"])
            rows = []
            for i, a in enumerate(p["attempts"], 1):
                cells = [str(i), esc(a.get("at", "")[5:16].replace("T", " "))]
                cells += [badge(a["statuses"].get(k, ""), SHORT.get(a["statuses"].get(k, ""), "-")) for k in keys]
                rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
            md('<div class="scroll-x"><table class="rtable"><thead><tr>'
               + "".join(f"<th>{esc(h)}</th>" for h in head) + "</tr></thead><tbody>" + "".join(rows)
               + "</tbody></table></div>")
            done = steps_done(q)
            st.caption(f"학습 단계: 5단계 중 {sum(done)}단계 완료 · 성찰 {'완료' if p['reflection'] else '전'}")
    if not any_rec:
        st.info("아직 점검한 기록이 없어요.")
    st.divider()
    record_tools()
    if any_rec:
        reset_box("전체 기록 지우기", "rc_all", "모든 기록 지우기", reset_all)


def record_tools() -> None:
    st.markdown("##### 학습 기록 파일")
    md('<p class="muted">답안은 서버에 저장되지 않아요. 새로고침하거나 창을 닫으면 사라지니, '
       '이어서 하려면 기록 파일을 내려받아 두세요. 파일에는 이름이 들어가지 않아요.</p>')
    c1, c2 = st.columns(2)
    with c1:
        try:
            data = rec.build_record(st.session_state.progress)
            st.download_button("기록 파일 내려받기", data=data, file_name="서논술형_학습기록.json",
                               mime="application/json", use_container_width=True,
                               disabled=not any(p["attempts"] for p in st.session_state.progress.values()))
        except Exception:
            st.error("기록 파일을 만들지 못했어요. 답안을 따로 복사해 두세요.")
    with c2:
        up = st.file_uploader("내려받아 둔 기록 파일(.json)을 올리면 이어서 할 수 있어요.", type=["json"], key="uploader")
        if up is not None and st.session_state.get("_loaded_file") != up.file_id:
            st.session_state["_loaded_file"] = up.file_id
            loaded, notes = rec.parse_record(up.getvalue(), QUESTIONS)
            if loaded is None:
                st.session_state.flash = ("err", " ".join(notes))
            else:
                st.session_state.progress.update(loaded)
                for qid, p in loaded.items():
                    if p["attempts"]:
                        st.session_state.drafts[qid] = p["attempts"][-1]["text"]
                        st.session_state.pop(akey(qid), None)
                st.session_state.flash = ("ok", "학습 기록을 불러왔어요. " + " ".join(notes))
            st.rerun()


# ════════════════════════════════════════════════════════════
def main() -> None:
    load_css()
    if DATA_ERROR or VALIDATION_ERRORS or not QUESTIONS:
        st.error("문항 데이터 오류: 문항을 불러오지 못했어요. 선생님께 알려 주세요.")
        with st.expander("선생님 확인용 자세한 내용"):
            if DATA_ERROR:
                st.code(DATA_ERROR)
            for e in VALIDATION_ERRORS:
                st.markdown(f"- {esc(e)}")
            if not DATA_ERROR and not VALIDATION_ERRORS:
                st.markdown("- data.py의 QUESTION_SETS에 문항이 없어요.")
        if not QUESTIONS:
            st.stop()
    init_state()
    page = st.session_state.page
    q = QUESTIONS.get(st.session_state.current or "")
    if page == "question" and q:
        page_question(q)
    elif page == "compare" and q:
        page_compare(q)
    elif page == "record":
        page_record()
    else:
        page_home()


main()
