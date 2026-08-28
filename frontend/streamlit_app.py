"""
Streamlit frontend for the Assessment Engine API.

This is a thin client: it doesn't know anything about the adaptive state
machine, grading, or the question bank — it just calls the FastAPI backend
(POST /assessment/generate-exam, POST /assessment/exam-process,
GET /assessment/{exam_id}/report) and renders the responses.

Run with:
    uv sync --extra frontend
    uv run streamlit run frontend/streamlit_app.py

Make sure the backend is running first (uv run uvicorn app.main:app --reload).
"""

import requests
import streamlit as st

DEFAULT_API_BASE = "http://localhost:8000"

st.set_page_config(page_title="محرك الامتحانات التكيفي", page_icon="📝", layout="centered")

st.markdown(
    """
    <style>
        .stApp { direction: rtl; text-align: right; }
        div[data-testid="stMetricLabel"] { text-align: right; }
        .stRadio > div { direction: rtl; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Session state defaults
# ---------------------------------------------------------------------------
def init_state():
    st.session_state.setdefault("api_base", DEFAULT_API_BASE)
    st.session_state.setdefault("phase", "setup")  # setup -> question -> finished
    st.session_state.setdefault("exam_id", None)
    st.session_state.setdefault("current_question", None)
    st.session_state.setdefault("question_timeout", None)
    st.session_state.setdefault("answered_count", 0)
    st.session_state.setdefault("results", None)
    st.session_state.setdefault("report_text", None)


init_state()


# ---------------------------------------------------------------------------
# Small HTTP helpers — every call is wrapped so network/HTTP errors show up
# as a friendly st.error instead of a stack trace.
# ---------------------------------------------------------------------------
def api_post(path: str, payload: dict, timeout: int = 20):
    url = f"{st.session_state.api_base}{path}"
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        return None, f"تعذر الاتصال بالسيرفر: {exc}"

    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        return None, f"({resp.status_code}) {detail}"

    return resp.json(), None


def api_get(path: str, timeout: int = 60):
    url = f"{st.session_state.api_base}{path}"
    try:
        resp = requests.get(url, timeout=timeout)
    except requests.RequestException as exc:
        return None, f"تعذر الاتصال بالسيرفر: {exc}"

    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        return None, f"({resp.status_code}) {detail}"

    return resp.json(), None


@st.cache_data(ttl=30, show_spinner=False)
def fetch_catalog(api_base: str):
    """
    Subjects -> topics available in whatever bank the backend has loaded
    right now (local JSON file today, maybe a remote endpoint tomorrow —
    the UI doesn't need to know or care). Cached for 30s per api_base so
    switching screens doesn't re-fetch on every rerun, but a newly-updated
    bank still shows up quickly without restarting the app.
    """
    try:
        resp = requests.get(f"{api_base}/assessment/catalog", timeout=15)
    except requests.RequestException as exc:
        return None, f"تعذر الاتصال بالسيرفر: {exc}"
    if resp.status_code >= 400:
        return None, f"({resp.status_code}) {resp.text}"
    return resp.json().get("subjects", {}), None


def reset_exam():
    for key in ("exam_id", "current_question", "question_timeout", "answered_count", "results", "report_text"):
        st.session_state[key] = None
    st.session_state.answered_count = 0
    st.session_state.phase = "setup"


# ---------------------------------------------------------------------------
# Sidebar: connection settings
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ الإعدادات")
    st.session_state.api_base = st.text_input("عنوان الـ API", value=st.session_state.api_base)

    if st.button("فحص الاتصال 🔌", use_container_width=True):
        try:
            r = requests.get(f"{st.session_state.api_base}/health", timeout=5)
            if r.ok:
                st.success("متصل بنجاح ✅")
            else:
                st.error(f"فشل الاتصال ({r.status_code})")
        except requests.RequestException as exc:
            st.error(f"تعذر الاتصال: {exc}")

    st.divider()
    if st.button("🔄 امتحان جديد", use_container_width=True):
        reset_exam()
        st.rerun()


# ---------------------------------------------------------------------------
# Screen 1: setup — student info + topics -> generate-exam
# ---------------------------------------------------------------------------
def render_setup():
    st.title("📝 محرك الامتحانات التكيفي")
    st.caption("امتحان تكيفي بيحدد مستوى الطالب (L1/L2/L3) في كل موضوع على حدة.")

    subjects, error = fetch_catalog(st.session_state.api_base)
    if error:
        st.error(f"تعذر تحميل قائمة المواد من السيرفر: {error}")
        st.info("تأكد إن الـ backend شغال (POST /assessment/catalog) وجرب زرار الاتصال في القائمة الجانبية.")
        return
    if not subjects:
        st.warning("بنك الأسئلة فاضي حاليًا — مفيش مواد متاحة نبدأ بيها امتحان.")
        return

    st.subheader("بيانات الطالب")
    student_id = st.text_input("رقم/اسم الطالب", value="S1")
    col1, col2 = st.columns(2)
    with col1:
        grade = st.text_input("الصف الدراسي", value="5")
    with col2:
        subject = st.selectbox(
            "المادة",
            options=sorted(subjects.keys()),
            help="القايمة دي جايه مباشرة من بنك الأسئلة اللي الـ backend محمّله دلوقتي.",
        )

    available_topics = subjects.get(subject, [])
    with st.form("setup_form"):
        topics = st.multiselect(
            "الموضوعات (بالترتيب اللي عايز الامتحان يمشي بيه)",
            options=available_topics,
            default=available_topics,
            help="الترتيب هنا بيتحول تلقائيًا لعلاقات تتابع بين الموضوعات (كل موضوع بعد اللي قبله). "
                 "القايمة دي بتتغيّر تلقائيًا حسب المادة اللي اخترتها فوق.",
        )
        submitted = st.form_submit_button("ابدأ الامتحان 🚀", type="primary", use_container_width=True)

    if not submitted:
        return

    if not student_id or not grade or not subject:
        st.error("لازم تملأ بيانات الطالب كلها.")
        return
    if not topics:
        st.error("لازم تختار موضوع واحد على الأقل.")
        return

    kg_edges = [[topics[i], topics[i + 1]] for i in range(len(topics) - 1)]
    tie_breaker_order = {t: i for i, t in enumerate(topics)}

    payload = {
        "student_id": student_id,
        "grade": grade,
        "subject": subject,
        "topics": topics,
        "kg_edges": kg_edges,
        "tie_breaker_order": tie_breaker_order,
    }

    with st.spinner("جاري تجهيز الامتحان..."):
        data, error = api_post("/assessment/generate-exam", payload)

    if error:
        st.error(f"تعذر بدء الامتحان: {error}")
        return

    st.session_state.exam_id = data["exam_id"]
    st.session_state.current_question = data["question"]
    st.session_state.question_timeout = data.get("question_timeout_seconds")
    st.session_state.phase = "question"
    st.session_state.answered_count = 0
    st.rerun()


# ---------------------------------------------------------------------------
# Screen 2: one question at a time -> exam-process
# ---------------------------------------------------------------------------
def render_question():
    q = st.session_state.current_question
    st.title("📝 الامتحان جارٍ...")
    st.caption(f"exam_id: `{st.session_state.exam_id}`  •  سؤال رقم {st.session_state.answered_count + 1}")

    st.subheader(f"📘 {q['topic_name']}  —  المستوى: {q['difficulty_level']}")
    if st.session_state.question_timeout:
        st.caption(f"⏱️ الوقت المسموح للإجابة: {st.session_state.question_timeout} ثانية")

    st.markdown(f"### {q['question']['text']}")

    options: dict = q["question"]["options"]
    labels = [f"{letter}) {text}" for letter, text in options.items()]
    letter_by_label = dict(zip(labels, options.keys()))

    if q["question_type"] == "MSQ":
        st.caption("اختر كل الإجابات الصحيحة:")
        choice = [
            label
            for label in labels
            if st.checkbox(label, key=f"msq_{q['question_id']}_{letter_by_label[label]}")
        ]
    else:
        choice = st.radio(
            "اختار الإجابة:",
            labels,
            index=None,
            key=f"radio_{q['question_id']}",
        )

    submit = st.button("إرسال الإجابة ✅", type="primary", disabled=not choice, use_container_width=True)

    if not submit:
        return

    selected_letter = (
        [letter_by_label[label] for label in choice]
        if q["question_type"] == "MSQ"
        else letter_by_label[choice]
    )
    payload = {
        "exam_id": st.session_state.exam_id,
        "question_id": q["question_id"],
        "student_answer": selected_letter,
    }

    with st.spinner("جاري إرسال الإجابة..."):
        data, error = api_post("/assessment/exam-process", payload)

    if error:
        st.error(f"حصل خطأ في إرسال الإجابة: {error}")
        return

    st.session_state.answered_count += 1

    if data["status"] == "exam_ended":
        st.session_state.results = data.get("results", [])
        st.session_state.phase = "finished"
    else:
        st.session_state.current_question = data["question"]
        st.session_state.question_timeout = data.get("question_timeout_seconds")

    st.rerun()


# ---------------------------------------------------------------------------
# Screen 3: exam ended -> full breakdown + optional LLM report
# ---------------------------------------------------------------------------
def render_finished():
    st.title("🎉 الامتحان خلص!")

    results = st.session_state.results or []
    all_answers = [a for topic in results for a in topic["answers"]]
    total_q = len(all_answers)
    total_correct = sum(1 for a in all_answers if a["is_correct"])

    c1, c2, c3 = st.columns(3)
    c1.metric("عدد الأسئلة", total_q)
    c2.metric("إجابات صحيحة", total_correct)
    c3.metric("النسبة", f"{(total_correct / total_q * 100):.0f}%" if total_q else "—")

    st.divider()
    st.subheader("📊 التفصيل حسب الموضوع")

    for topic in results:
        level = topic["confirmed_level"]
        with st.expander(f"📘 {topic['topic_name']}  —  المستوى المؤكد: **{level}**", expanded=True):
            if not topic["answers"]:
                st.caption("لم يتم الوصول لهذا الموضوع (الامتحان انتهى قبله).")
                continue
            for ans in topic["answers"]:
                icon = "✅" if ans["is_correct"] else "❌"
                st.markdown(f"**{icon} [{ans['difficulty']}] {ans['question_text']}**")
                opts_line = "   •   ".join(f"{k}) {v}" for k, v in ans["options"].items())
                st.caption(opts_line)
                if ans["is_correct"]:
                    st.write(f"إجابة الطالب: **{ans['student_answer']}** ✔️")
                else:
                    st.write(
                        f"إجابة الطالب: **{ans['student_answer']}** ❌  "
                        f"—  الإجابة الصحيحة: **{ans['correct_answer']}** ✔️"
                    )
                st.markdown("---")

    st.divider()
    st.subheader("📄 التقرير النهائي (LLM)")

    if st.button("توليد التقرير", use_container_width=True):
        with st.spinner("جاري توليد التقرير... ده ممكن ياخد شوية ثواني"):
            data, error = api_get(f"/assessment/{st.session_state.exam_id}/report")
        if error:
            st.warning(f"تعذر توليد التقرير: {error}")
        else:
            st.session_state.report_text = data["report"]

    if st.session_state.report_text:
        st.markdown(st.session_state.report_text)

    st.divider()
    if st.button("🔄 ابدأ امتحان جديد", use_container_width=True):
        reset_exam()
        st.rerun()


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------
if st.session_state.phase == "setup":
    render_setup()
elif st.session_state.phase == "question":
    render_question()
elif st.session_state.phase == "finished":
    render_finished()
