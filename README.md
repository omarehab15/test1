# Assessment Engine — FastAPI (Feature-based structure)

نفس الـ adaptive assessment engine (L1/L2/L3 topic-by-topic)، بعد ما اتعمله refactor
لـ feature-based structure وبقى شغال كـ FastAPI service بدل ما يكون plain Python callables.

## البنية

```
app/
├── main.py                 # نقطة تشغيل السيرفر (uvicorn)
├── core/
│   ├── config.py           # الإعدادات (env vars / .env)
│   └── llm_client.py       # عميل الـ LLM الموحّد (Anthropic / Groq / OpenRouter)
└── assessment/              # الـ feature نفسه
    ├── router.py            # الـ FastAPI endpoints
    ├── service.py           # منطق العمل: exam engine + grading + topic sort + report
    ├── repository.py        # طبقة الوصول للداتا: question bank (JSON) + session store (in-memory)
    ├── schemas.py            # Pydantic request/response models
    ├── models.py              # الـ domain models (dataclasses/enums)
    └── data/
        └── questions.json    # بنك الأسئلة (sample data)
frontend/
└── streamlit_app.py         # واجهة Streamlit بسيطة بتتكلم مع الـ API فوق
```

كل ملف مسؤول عن حاجة واحدة بس:

- **router.py**: طبقة الـ HTTP بس — يتحقق من الـ request، يستدعي الـ service، يترجم الأخطاء لـ HTTP errors.
- **service.py**: كل منطق العمل (state machine, grading, topic ordering, LLM report generation).
- **repository.py**: الوصول للداتا فقط (قراءة بنك الأسئلة من JSON، تخزين الـ sessions في الذاكرة). ده الطبقة اللي هتتبدل لـ DB حقيقي بعدين من غير ما تلمس service.py.
- **schemas.py**: شكل الـ request/response اللي بيتكلم بيه الـ client (منفصل عن الـ domain models).
- **models.py**: الـ domain objects الداخلية (Question, ExamSession, enums...).

## التشغيل بـ uv

```bash
# 1) تثبيت الاعتماديات (هيعمل .venv تلقائي ويقرأ/يعمل uv.lock)
uv sync

# 2) (اختياري) لو محتاج endpoint التقرير، جهّز الـ .env
cp .env.example .env
# واملأ ANTHROPIC_API_KEY

# 3) شغّل السيرفر
uv run python -m app.main
# أو
uv run uvicorn app.main:app --reload
```

السيرفر هيشتغل على `http://localhost:8000` (قابل للتعديل عبر `API_HOST` / `API_PORT` في `.env`).

> ملاحظة: `uv.lock` متضمّن في المشروع، فـ `uv sync` هيثبّت نفس نسخ المكتبات بالظبط.
> لو مش عايز تستخدم uv، البديل العادي:
> ```bash
> pip install -e .
> python -m app.main
> ```

docs تفاعلية (Swagger) متاحة تلقائيًا على `http://localhost:8000/docs`.

## الـ Endpoints

| Method | Path                              | الوظيفة                                            |
|--------|-----------------------------------|-----------------------------------------------------|
| GET    | `/assessment/catalog`             | يرجّع subjects → topics الموجودة فعليًا في البنك المحمّل حاليًا |
| POST   | `/assessment/generate-exam`       | يبني ترتيب الموضوعات ويرجّع أول سؤال                 |
| POST   | `/assessment/exam-process`        | يستقبل إجابة الطالب، يصحّحها، ويرجّع السؤال الجاي أو ينهي الامتحان |
| GET    | `/assessment/{exam_id}/report`    | يولّد تقرير نهائي (عبر LLM) بعد انتهاء الامتحان (متخزّن بعد أول مرة، طلب تاني بيرجّع نفس النص من غير ما ينده على الـ LLM تاني) |
| GET    | `/health`                          | health check                                          |

### Mixed question types

Each exam always uses the mixed question mode. For every topic and difficulty,
the engine can select either `MCQ` or `MSQ`, prefers alternating the type when
both are available, and falls back to the available type when one is missing.
The submitted `student_answer` is a string for MCQ (for example, `"B"`) and a
list of option keys for MSQ (for example, `["A", "C"]`).

### مثال: توليد امتحان

```bash
curl -X POST http://localhost:8000/assessment/generate-exam \
  -H "Content-Type: application/json" \
  -d '{
    "student_id": "S1",
    "grade": "5",
    "subject": "Math",
    "topics": ["Addition", "Subtraction"],
    "kg_edges": [["Addition", "Subtraction"]],
    "tie_breaker_order": {"Addition": 1, "Subtraction": 2}
  }'
```

## اختيار مزوّد الـ LLM (Anthropic / Groq / OpenRouter)

تقرير الامتحان (`GET /assessment/{exam_id}/report`) بيتولّد عن طريق LLM، والمزوّد
قابل للتبديل من `.env` بس، من غير أي تعديل في الكود:

```env
LLM_PROVIDER=anthropic   # أو groq أو openrouter
```

لكل مزوّد مفتاح وموديل خاص بيه في نفس الملف:

```env
# Anthropic
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-sonnet-4-6

# Groq
GROQ_API_KEY=
GROQ_MODEL=llama-3.3-70b-versatile

# OpenRouter
OPENROUTER_API_KEY=
OPENROUTER_MODEL=openai/gpt-4o-mini
```

المنطق كله في `app/core/llm_client.py` — فيه دالة واحدة بس `generate_text(system, user)`
بترجع نص، وهي اللي بتقرر تتكلم مع أنهي مزوّد حسب `LLM_PROVIDER`. `service.py` مش
عارف ولا مهتم بمين المزوّد؛ لو حبيت تضيف مزوّد جديد (زي Together أو Fireworks)،
المكان الوحيد اللي هتلمسه هو `llm_client.py`.

لو المزوّد المختار مفيهوش مفتاح API متظبط، الـ endpoint هيرجّع `503` برسالة واضحة
بدل ما يكسر، وده بتشوفه في `router.py` (بيمسك `LLMConfigError`).

## واجهة Streamlit

فيه واجهة بسيطة في `frontend/streamlit_app.py` بتتكلم مع الـ API عن طريق HTTP requests
عادية — مفيهاش أي منطق عمل، هي بس بتنده على الـ 3 endpoints وبتعرض الرد.

```bash
# 1) ثبّت اعتماديات الـ frontend (بالإضافة للـ backend)
uv sync --extra frontend

# 2) شغّل الـ backend في terminal
uv run uvicorn app.main:app --reload

# 3) شغّل الواجهة في terminal تاني
uv run streamlit run frontend/streamlit_app.py
```

هتفتح تلقائيًا على `http://localhost:8501`. من جوا الواجهة نفسها فيه textbox في الـ
sidebar تقدر تغيّر بيه عنوان الـ API لو الـ backend شغال على host/port مختلف.

الواجهة فيها 3 شاشات:
1. **بدء الامتحان**: بيانات الطالب + اختيار الموضوعات.
2. **سؤال سؤال**: بتعرض السؤال والاختيارات، وبتبعت الإجابة وتجيب اللي بعده.
3. **النتيجة النهائية**: تفصيل كامل لكل سؤال (صح/غلط + الإجابة الصحيحة)، مع زرار لتوليد
   التقرير النهائي عن طريق LLM.

## بنك الأسئلة: مصدر واحد (source) + snapshot لكل امتحان

`QuestionRepository` (في `repository.py`) هو المصدر الكامل — دلوقتي بيقرأ من
`app/assessment/data/questions.json` مرة واحدة عند أول request، وبعدين بيفضل في
الذاكرة. لما endpoint خارجي حقيقي (subject+grade) يبقى جاهز، المكان الوحيد اللي
هيتغيّر هو `QuestionRepository.get_questions_for_exam()` — كل حاجة تانية (الـ
service، الـ state machine، الـ report) هتفضل شغالة زي ما هي.

كل امتحان (`generate_exam`) بيسحب snapshot خاص بيه بس عن طريق
`get_questions_for_exam(subject, grade, topics)`، وبيتحفظ مع الـ `ExamSession`
نفسها (`session.bank`) لحد ما التقرير يتولّد. الفايدة:
- كل الأسئلة اللي بتتسأل وبتتصحّح وبتظهر في التقرير مضمون إنها من نفس المجموعة
  اللي اتجابت وقت بداية الامتحان بالظبط، حتى لو البنك المصدر اتغيّر في نفس الوقت.
- مفيش داعي لإضافة `grade` كجزء من مفتاح المطابقة داخل الـ snapshot — هو أصلاً
  سكوپه صح من وقت ما اتجاب.
- `validate_coverage()` بتتنده على الـ snapshot ده بالظبط جوه `generate_exam`
  قبل ما أي سؤال يتبعت للطالب؛ لو فيه نقص (topic/difficulty/type مفيهوش أسئلة)،
  الـ request بترجع `400` فورًا بدل ما تنكسر لاحقًا في نص الامتحان.
- بالإضافة لده، عند تشغيل السيرفر (`app/main.py` startup event) فيه فحص عام
  (coarse) على البنك المصدر كله (كل subject/topic بيه) وبيسجّل `warning` في
  الـ logs لو فيه فجوات — تحذير غير مانع، عشان طبيعي إن البنك ينمو تدريجيًا.

## الـ cooldown: global ومنفصل عن أي snapshot

الـ cooldown (منع تكرار نفس السؤال بسرعة) اتفصل في `CooldownRegistry` مستقلة
تمامًا عن `QuestionRepository` وعن أي `ExamQuestionBank` (snapshot). كده بيفضل
مشترك عبر كل الطلاب وكل الامتحانات زي ما كان مقصود من الأول، حتى بعد ما بقى
كل امتحان ليه snapshot خاص بيه.

## ملاحظات تانية

- تخزين الـ sessions لسه in-memory dict، مقصود كـ MVP.
- `QUESTION_BANK_PATH` في الـ `.env` ممكن يوجّه لبنك أسئلة تاني بدل الـ sample data.
- بنك الأسئلة اتصلّح: أسئلة الـ Subtraction كانت غلط رياضيًا (نصها بيقول طرح بس الاختيارات كانت محسوبة كأنها جمع)، واتظبطت. وكمان مكان الإجابة الصح بقى موزّع عشوائيًا على A/B/C/D بدل ما يكون دايمًا A.
- لما الامتحان يخلص (`status: "exam_ended"` من `/assessment/exam-process`)، الرد بيرجّع `results`: تفصيل كامل موضوع-موضوع لكل سؤول اتسأل — نص السؤال، اختياراته، إجابة الطالب، الإجابة الصح، وهل كانت صح ولا لأ.
- الـ logging: `LOG_LEVEL` في الـ `.env` (افتراضيًا `INFO`) بيتحكم في مستوى التفاصيل. بيتسجّل: تحميل البنك وأي فجوة فيه، كل امتحان بيتولّد، كل إجابة وتحوّل state، نهاية الامتحان، وكل مرة التقرير بيتولّد (أو بيتجاب من الكاش).

## اختبارات

```bash
uv sync --extra dev
uv run pytest
```

الاختبارات في `tests/` بتغطي: ترتيب الموضوعات (topological sort + كشف الـ
cycles)، منطق التصحيح، طبقة الـ repository (فلترة الـ snapshot، الـ
cooldown العالمي، سلوك الاستبعاد/الاستنفاد)، الـ state machine بكل مساراتها
(BELOW_L1 / L1 / L2 / L3 من أول محاولة / L3 عن طريق retry)، وكاش التقرير
(التأكد إن الـ LLM بيتنده عليه مرة واحدة بس حتى لو التقرير اتطلب أكتر من مرة).
