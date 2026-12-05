import re
import time
import zlib
import calendar
import html as H
import datetime as dt
import pandas as pd
import streamlit as st
from google import genai

# Бірінші модель істемесе, келесісіне ауысады (атауын Google AI Studio-дан тексеріңіз)
MODELS = ["gemini-3.8-flash", "gemini-3.5-flash"]
MONTHS = ["Қаңтар", "Ақпан", "Наурыз", "Сәуір", "Мамыр", "Маусым",
          "Шілде", "Тамыз", "Қыркүйек", "Қазан", "Қараша", "Желтоқсан"]
PROGRAMS = {"architecture": "Архитектура", "design": "Дизайн",
            "construction": "Құрылыс", "engineering": "Инженерия"}

st.set_page_config(page_title="Unifly", page_icon="🎓", layout="wide")

st.markdown("""
<style>
.block-container{max-width:1150px;padding-top:2rem}
.hero{background:linear-gradient(135deg,#0A2A66,#050B16);border:1px solid #1B3A7A;
  border-radius:18px;padding:22px 26px;margin-bottom:18px}
.hero h1{margin:0;font-size:2rem}.hero p{margin:4px 0 0;color:#B9C7E6}
.card{background:#0E1B33;border:1px solid #1B3A7A;border-radius:14px;padding:16px 18px;margin-bottom:12px}
.card h4{margin:0 0 6px;font-size:1.05rem}
.chip{display:inline-block;background:#12306B;color:#fff;border-radius:999px;padding:2px 10px;
  font-size:.78rem;margin:0 6px 6px 0}
.chip.w{background:#fff;color:#050B16}
.muted{color:#9FB2D8;font-size:.88rem}
.price{font-size:1.15rem;font-weight:700}
table.cal{width:100%;border-collapse:collapse;table-layout:fixed}
table.cal th{color:#9FB2D8;font-weight:600;padding:6px;text-align:center}
table.cal td{height:96px;vertical-align:top;border:1px solid #1B3A7A;background:#0A1527;padding:4px;font-size:.78rem}
table.cal td.empty{background:#050B16}
table.cal td.today{border:2px solid #fff}
table.cal .d{font-weight:700;color:#B9C7E6}
table.cal .ev{display:block;background:#2F6BFF;color:#fff;border-radius:6px;padding:1px 5px;margin-top:3px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
""", unsafe_allow_html=True)


# ---------------- Деректер ----------------
@st.cache_data
def load_data():
    df = pd.read_csv("programs.csv")
    for c in ["tuition_min", "tuition_max", "living_min", "living_max", "gpa_min", "gpa_max"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["total_min"] = df["tuition_min"] + df["living_min"] * 12
    df["total_max"] = df["tuition_max"] + df["living_max"] * 12
    df["dates"] = df["deadline_dates"].fillna("").apply(
        lambda s: [dt.date.fromisoformat(x) for x in s.split(";") if x])
    df["label"] = df["university"] + " — " + df["program"]
    return df


@st.cache_data
def load_news():
    try:
        return pd.read_csv("news.csv")
    except FileNotFoundError:
        return pd.DataFrame(columns=["title", "summary", "category", "when", "source"])


def money(lo, hi, suffix=""):
    if pd.isna(lo):
        return "деректе жоқ"
    lo, hi = int(lo), int(hi if pd.notna(hi) else lo)
    return f"${lo:,}{suffix}" if lo == hi else f"${lo:,}–{hi:,}{suffix}"


def ask_gemini(client, prompt):
    last_error = None
    for model in MODELS:
        for attempt in range(3):
            try:
                return client.models.generate_content(model=model, contents=prompt).text
            except Exception as e:
                last_error = e
                msg = str(e)
                if "503" in msg or "429" in msg or "UNAVAILABLE" in msg:
                    time.sleep(2 * (attempt + 1))
                    continue
                break
    raise last_error


df = load_data()

# ---------------- Сүзгілер (бүйір панель) ----------------
st.sidebar.header("Сүзгілер")
progs = st.sidebar.multiselect("Мамандық", list(PROGRAMS), format_func=PROGRAMS.get)
budget = st.sidebar.number_input("Жылдық бюджет (USD, оқу + тұру)", 0, 100000, 12000, step=500)
unknown = st.sidebar.checkbox("Бағасы белгісіздерді де көрсету", value=True)
cities = st.sidebar.multiselect("Қала", sorted(df["city"].dropna().unique()))
langs = st.sidebar.multiselect("Оқыту тілі", sorted(df["language"].dropna().unique()))
no_portfolio = st.sidebar.checkbox("Портфолиосыз бағдарламалар ғана")

found = df.copy()
ok = found["total_min"] <= budget
found = found[ok | (found["total_min"].isna() & unknown)]
if progs:
    found = found[found["program"].isin(progs)]
if cities:
    found = found[found["city"].isin(cities)]
if langs:
    found = found[found["language"].isin(langs)]
if no_portfolio:
    found = found[found["portfolio_required"].astype(str).str.upper() == "NO"]
found = found.sort_values("total_min", na_position="last")


# ---------------- ЖИ көмекші (бөлек батырма → терезе) ----------------
@st.dialog("🤖 ЖИ көмекші", width="large")
def ai_dialog():
    st.write("Жағдайыңызды жазыңыз: бюджет, қала, тіл, портфолио, GPA.")
    text = st.text_area("Сіздің жағдайыңыз", height=110,
                        placeholder="Мысалы: бюджетім жылына 8000 доллар, ағылшынша, портфолиом жоқ, GPA 3.2.")
    if st.button("Ұсыныс алу", type="primary"):
        if not text.strip():
            st.warning("Алдымен жағдайыңызды жазыңыз.")
        else:
            try:
                client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
                data_text = df.drop(columns=["source", "dates", "label", "deadline_dates"]) \
                              .to_json(orient="records", force_ascii=False)
                prompt = f"""Сен Түркиядағы магистратураны таңдауға көмектесетін кеңесшісің.
Пайдаланушы Қазақстандық студент. Оның жағдайы:
\"\"\"{text}\"\"\"

Төменде бағдарламалар базасы (JSON). Тек осы базадағы деректі қолдан, жоқ ақпаратты ойдан қоспа.
Мәлімет жоқ болса, «деректе жоқ» деп жаз. total_min/total_max = оқу ақысы + 12 айлық тұру шығыны (USD).

Тапсырма:
1. Жағдайға ең қолайлы 3 бағдарламаны таңда (3-ке жетпесе, неше болса сонша).
2. Әрқайсысы үшін: неге сәйкес келетінін, жылдық толық шығынды, дедлайнды, тәуекелдерді жаз.
3. Соңында осы бағдарламаларға құжат дайындау жоспарын бер.
4. Ештеңе сәйкес келмесе, ашық айт және не өзгерту керектігін ұсын.
Жауапты қазақ тілінде, түсінікті тізіммен жаз. Соңында баға мен мерзімді ресми сайттан тексеруді ескерт.

База: {data_text}"""
                with st.spinner("ЖИ ойланып жатыр..."):
                    st.session_state["ai_answer"] = ask_gemini(client, prompt)
            except Exception as e:
                st.session_state["ai_answer"] = None
                msg = str(e)
                if "503" in msg or "UNAVAILABLE" in msg:
                    st.error("Google серверлері қазір бос емес. 1 минуттан кейін қайталаңыз.")
                else:
                    st.error(f"ЖИ қатесі: {e}")
    if st.session_state.get("ai_answer"):
        st.markdown(st.session_state["ai_answer"])


# ---------------- Шапка және навигация ----------------
st.markdown('<div class="hero"><h1>🎓 Unifly</h1>'
            '<p>Түркиядағы магистратураны таңдауға көмектесетін сервис</p></div>',
            unsafe_allow_html=True)

PAGES = {"search": "🔎 Іздеу", "calendar": "📅 Күнтізбе", "news": "📰 Жаңалықтар", "check": "🧾 Чек-лист"}
st.session_state.setdefault("page", "search")
cols = st.columns(len(PAGES) + 1)
for col, (key, name) in zip(cols, PAGES.items()):
    if col.button(name, use_container_width=True,
                  type="primary" if st.session_state["page"] == key else "secondary"):
        st.session_state["page"] = key
        st.rerun()
if cols[-1].button("🤖 ЖИ көмекші", use_container_width=True):
    ai_dialog()

page = st.session_state["page"]
st.write("")

# ================= 1. ІЗДЕУ =================
if page == "search":
    c1, c2 = st.columns(2)
    c1.metric("Табылған бағдарламалар", len(found))
    cheapest = found["total_min"].min()
    c2.metric("Ең арзан жылдық шығын", money(cheapest, cheapest))
    if found.empty:
        st.warning("Сәйкес бағдарлама табылмады. Бюджетті көбейтіп немесе сүзгіні азайтып көріңіз.")
    for _, r in found.iterrows():
        sch = r["scholarship"] if isinstance(r["scholarship"], str) and r["scholarship"] else "деректе жоқ"
        dl = H.escape(str(r["deadline"])) if pd.notna(r["deadline"]) else "деректе жоқ"
        pf = {"YES": "Портфолио керек", "NO": "Портфолио керек емес"}.get(str(r["portfolio_required"]), "Портфолио: деректе жоқ")
        st.markdown(f"""<div class="card">
<h4>{H.escape(r['university'])}</h4>
<span class="chip w">{PROGRAMS.get(r['program'], r['program'])}</span>
<span class="chip">📍 {H.escape(str(r['city']))}</span><span class="chip">🗣 {H.escape(str(r['language']))}</span>
<span class="chip">{pf}</span>
<div class="price">{money(r['total_min'], r['total_max'], ' / жыл')}</div>
<div class="muted">Оқу: {money(r['tuition_min'], r['tuition_max'])} · Тұру: {money(r['living_min'], r['living_max'], ' / ай')} ·
Стипендия: {H.escape(sch)}</div>
<div class="muted">📅 Дедлайн: {dl}</div></div>""", unsafe_allow_html=True)

# ================= 2. КҮНТІЗБЕ =================
elif page == "calendar":
    events = {}
    for _, r in found.iterrows():
        for d in r["dates"]:
            events.setdefault(d, []).append(r["university"])
    today = dt.date.today()
    if "cal" not in st.session_state:
        future = sorted(events)
        first = next((d for d in future if d >= today), future[0] if future else today)
        st.session_state["cal"] = (first.year, first.month)
    y, m = st.session_state["cal"]

    a, b, c = st.columns([1, 3, 1])
    if a.button("◀ Алдыңғы", use_container_width=True):
        st.session_state["cal"] = (y - 1, 12) if m == 1 else (y, m - 1)
        st.rerun()
    b.markdown(f"<h3 style='text-align:center;margin:0'>{MONTHS[m - 1]} {y}</h3>", unsafe_allow_html=True)
    if c.button("Келесі ▶", use_container_width=True):
        st.session_state["cal"] = (y + 1, 1) if m == 12 else (y, m + 1)
        st.rerun()

    head = "".join(f"<th>{d}</th>" for d in ["Дс", "Сс", "Ср", "Бс", "Жм", "Сб", "Жс"])
    rows = ""
    for week in calendar.Calendar(0).monthdayscalendar(y, m):
        tds = ""
        for day in week:
            if day == 0:
                tds += '<td class="empty"></td>'
                continue
            d = dt.date(y, m, day)
            evs = "".join(f'<span class="ev" title="{H.escape(u)}">{H.escape(u)}</span>' for u in events.get(d, []))
            tds += f'<td class="{"today" if d == today else ""}"><span class="d">{day}</span>{evs}</td>'
        rows += f"<tr>{tds}</tr>"
    st.markdown(f'<table class="cal"><tr>{head}</tr>{rows}</table>', unsafe_allow_html=True)

    st.subheader("Осы айдағы дедлайндар")
    month_ev = sorted((d, u) for d, us in events.items() if (d.year, d.month) == (y, m) for u in us)
    if month_ev:
        for d, u in month_ev:
            left = (d - today).days
            note = f"{left} күн қалды" if left >= 0 else "мерзімі өтті"
            st.markdown(f"- **{d.strftime('%d.%m.%Y')}** — {u} ({note})")
    else:
        st.info("Бұл айда нақты дедлайн жоқ.")
    with st.expander("Нақты күні белгісіз дедлайндар (мәтін түрінде)"):
        for _, r in found[found["dates"].apply(len) == 0].iterrows():
            st.markdown(f"- **{r['label']}**: {r['deadline'] if pd.notna(r['deadline']) else 'деректе жоқ'}")
    st.caption("Күнтізбеде тек нақты күні бар дедлайндар көрсетіледі. Мерзімді ресми сайттан тексеріңіз.")

# ================= 3. ЖАҢАЛЫҚТАР =================
elif page == "news":
    news = load_news()
    st.header("📰 Жаңалықтар")
    if news.empty:
        st.info("Жаңалықтар әзірге жоқ. news.csv файлына жолдар қосыңыз.")
    else:
        cats = ["Барлығы"] + sorted(news["category"].dropna().unique())
        cat = st.radio("Санат", cats, horizontal=True)
        shown = news if cat == "Барлығы" else news[news["category"] == cat]
        for _, n in shown.iterrows():
            st.markdown(f"""<div class="card"><span class="chip w">{H.escape(str(n['category']))}</span>
<span class="muted">{H.escape(str(n['when']))}</span>
<h4>{H.escape(str(n['title']))}</h4><div>{H.escape(str(n['summary']))}</div>
<div class="muted"><a href="{H.escape(str(n['source']))}" target="_blank">Дереккөз ↗</a></div></div>""",
                        unsafe_allow_html=True)

# ================= 4. САЛЫСТЫРУ ЖӘНЕ ЧЕК-ЛИСТ =================
else:
    st.header("⚖️ Салыстыру және 🧾 чек-лист")
    st.session_state.setdefault("done", set())
    st.session_state.setdefault("picked", [])
    options = found["label"].tolist()
    default = [x for x in st.session_state["picked"] if x in options]
    chosen = st.multiselect("Бағдарламаларды таңдаңыз (2–3)", options, default=default, max_selections=3)
    st.session_state["picked"] = chosen

    if not chosen:
        st.info("Салыстыру және чек жасау үшін бағдарлама таңдаңыз.")
    else:
        sel = found[found["label"].isin(chosen)].set_index("label")
        cmp = pd.DataFrame({
            "Қала": sel["city"], "Тіл": sel["language"], "Тезис": sel["thesis"],
            "Оқу ақысы": [money(a, b) for a, b in zip(sel["tuition_min"], sel["tuition_max"])],
            "Тұру / ай": [money(a, b) for a, b in zip(sel["living_min"], sel["living_max"])],
            "Жылдық барлығы": [money(a, b) for a, b in zip(sel["total_min"], sel["total_max"])],
            "Стипендия": sel["scholarship"].replace("", "деректе жоқ"),
            "Дедлайн": sel["deadline"], "Портфолио": sel["portfolio_required"],
        }).T.fillna("—").astype(str)
        st.table(cmp)

        st.subheader("✅ Құжаттар")
        items = {}
        for label, row in sel.iterrows():
            st.markdown(f"**{label}**")
            docs = [d.strip() for d in re.split(r"[;,]", str(row["documents"]))
                    if d.strip() and d.strip().lower() != "nan"]
            items[label] = []
            for d in docs:
                key = f"{label}|{d}"
                val = st.checkbox(d, value=key in st.session_state["done"], key=f"cb-{key}")
                (st.session_state["done"].add if val else st.session_state["done"].discard)(key)
                items[label].append((d, val))

        # ---- Kaspi-стиліндегі чек ----
        total = sum(len(v) for v in items.values())
        done = sum(1 for v in items.values() for _, ok_ in v if ok_)
        now = dt.datetime.now()
        num = zlib.crc32("".join(sorted(chosen)).encode()) % 10**8
        body = ""
        for label, lst in items.items():
            r = sel.loc[label]
            body += f"<div class='hd'>{H.escape(label)}</div>"
            body += f"<div class='row'><span>Дедлайн</span><span>{H.escape(str(r['deadline']))}</span></div>"
            for d, ok_ in lst:
                body += f"<div class='row'><span>{'✓' if ok_ else '☐'} {H.escape(d)}</span></div>"
            body += "<div class='sep'></div>"
        est_lo = sel["total_min"].min()
        receipt = f"""<!doctype html><html><head><meta charset="utf-8"><style>
body{{margin:0;background:#050B16;font-family:'Courier New',monospace;padding:18px}}
.r{{max-width:380px;margin:auto;background:#fff;color:#050B16;padding:22px 20px;border-radius:6px}}
.t{{text-align:center;font-weight:700;font-size:20px;letter-spacing:2px}}
.s{{text-align:center;font-size:12px;color:#333;margin-bottom:8px}}
.sep{{border-top:2px dashed #050B16;margin:10px 0}}
.hd{{font-weight:700;margin:8px 0 4px;background:#0A2A66;color:#fff;padding:3px 6px}}
.row{{display:flex;justify-content:space-between;gap:10px;font-size:13px;margin:3px 0}}
.tot{{display:flex;justify-content:space-between;font-weight:700;font-size:16px}}
.bar{{height:8px;background:#ddd;margin:8px 0}}.bar i{{display:block;height:8px;background:#0A2A66;width:{int(100*done/max(total,1))}%}}
.code{{height:44px;margin-top:12px;background:repeating-linear-gradient(90deg,#050B16 0 2px,#fff 2px 5px,#050B16 5px 6px,#fff 6px 10px)}}
.f{{text-align:center;font-size:11px;margin-top:8px;color:#333}}
</style></head><body><div class="r">
<div class="t">UNIFLY</div><div class="s">ҚҰЖАТТАР ЧЕГІ</div><div class="sep"></div>
<div class="row"><span>Күні</span><span>{now:%d.%m.%Y %H:%M}</span></div>
<div class="row"><span>Чек №</span><span>{num:08d}</span></div><div class="sep"></div>
{body}
<div class="tot"><span>ДАЙЫН</span><span>{done} / {total}</span></div>
<div class="bar"><i></i></div>
<div class="row"><span>Мин. жылдық шығын</span><span>{money(est_lo, est_lo)}</span></div>
<div class="code"></div>
<div class="f">Рахмет! Мерзімді ресми сайттан тексеріңіз.</div></div></body></html>"""

        st.subheader("🧾 Чек")
        preview = re.sub(r"body\{[^}]*\}", ".w{background:#050B16;padding:18px;border-radius:12px}", receipt, count=1)
        preview = preview.replace("<body>", "<body><div class='w'>").replace("</body>", "</div></body>")
        preview = re.sub(r"<!doctype html>|</?html>|</?head>|<meta[^>]*>|</?body[^>]*>", "", preview)
        st.html(preview)
        st.download_button("⬇️ Чекті жүктеп алу", receipt, file_name=f"unifly_chek_{num:08d}.html",
                           mime="text/html", type="primary")
        st.caption("Жүктелген файлды браузерде ашып, «Print → Save as PDF» арқылы PDF-ке айналдыруға болады.")

st.caption("Деректер ақпараттық мақсатта. Нақты баға мен мерзімдерді ресми сайттан тексеріңіз.")
