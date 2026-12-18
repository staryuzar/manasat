from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from platforms.config import load_config, resolve_path
from platforms.db import PlatformsDB
from platforms.mt5_readonly import inspect_dedicated_terminal

st.set_page_config(
    page_title="برنامج المنصات | لوحة التحكم",
    page_icon="◉",
    layout="wide",
    initial_sidebar_state="collapsed",
)

CFG = load_config()
ROOT = Path(CFG["_root"])
DB = PlatformsDB(resolve_path(CFG, CFG["storage"]["database_path"]))
TIMEFRAMES = CFG["timeframes"]
FRAME_KEYS = [item["key"] for item in TIMEFRAMES]

st.markdown(
    """
    <style>
    :root { color-scheme: dark; }
    .stApp { background: #08111d; color: #e7edf5; }
    .block-container { max-width: 1540px; padding-top: 1.05rem; padding-bottom: 2rem; }
    [data-testid="stHeader"] { background: rgba(8,17,29,.88); }
    [data-testid="stMetric"] { background: #101e2d; border: 1px solid #26384d;
      border-radius: 14px; padding: 13px 16px; min-height: 108px; }
    [data-testid="stMetricLabel"] { color: #a9bdd2; font-size: .88rem; }
    [data-testid="stMetricValue"] { color: #f0f5fb; font-size: 1.42rem; }
    [data-testid="stTabs"] button { font-size: .98rem; }
    .hero { border: 1px solid #293d54; border-radius: 18px; padding: 20px 24px;
      background: linear-gradient(115deg,#102033 0%,#172b40 58%,#1a3045 100%);
      margin-bottom: 14px; }
    .hero h1 { color: #f6f9fc; font-size: 1.85rem; margin: 0; font-weight: 750; }
    .hero p { color: #b7c6d6; margin: 7px 0 0 0; font-size: .94rem; }
    .section-title { color: #e9f0f8; font-size: 1.12rem; font-weight: 700; margin: 4px 0 10px; }
    .panel { background:#101d2b; border:1px solid #293a4e; border-radius:15px;
      padding:14px 16px; margin:4px 0 12px; }
    .muted { color:#9baec2; font-size:.84rem; }
    .frame-head { color:#eff5fb; font-size:1.14rem; font-weight:700; margin-bottom:3px; }
    .frame-sub { color:#9db1c6; font-size:.82rem; margin-bottom:8px; }
    .value-empty { color:#91a4b7; font-size:1.85rem; font-weight:750; padding:2px 0; }
    .small-note { color:#9eb0c3; font-size:.82rem; line-height:1.6; }
    .stAlert { border-radius: 13px; }
    div[data-testid="stVerticalBlockBorderWrapper"] { border-color:#2a3d52; border-radius:14px; }
    </style>
    <div class="hero">
      <h1>برنامج المنصات</h1>
      <p>لوحة متابعة مستقلة لملخصات BTC المرئية، وقارئ الشوكة، وحالة محرك E8 وخبير MIR8.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

st.warning(
    "القراءة البصرية تقدير لموضع الشوكة من الصورة وليست قيمة رقمية رسمية من TradingView. "
    "يلزم معايرة مستقلة لكل إطار والتحقق من الدقة قبل أي اعتماد. E8 وMIR8 والتداول الحي معطّلة.",
    icon="⚠️",
)


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def timestamp_age(value: str | None) -> str:
    if not value:
        return "لا يوجد وقت مسجل"
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        seconds = max(0, int((datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()))
    except (TypeError, ValueError):
        return "وقت غير صالح"
    if seconds < 60:
        return f"منذ {seconds} ثانية"
    if seconds < 3600:
        return f"منذ {seconds // 60} دقيقة"
    return f"منذ {seconds // 3600} ساعة"


def calibration_is_ready(item: Any) -> bool:
    required = {
        "center_x_ratio", "center_y_ratio", "arc_start_deg", "arc_end_deg",
        "radius_min_ratio", "radius_max_ratio", "scale_min", "scale_max",
    }
    return isinstance(item, dict) and required.issubset(item)


def widget_html(symbol: str, interval: str, theme: str, transparent: bool, frame_key: str) -> str:
    settings = {
        "colorTheme": theme,
        "displayMode": "single",
        "isTransparent": transparent,
        "locale": CFG["tradingview"].get("locale", "en"),
        "interval": interval,
        "disableInterval": True,
        "width": "100%",
        "height": 330,
        "symbol": symbol,
        "showIntervalTabs": False,
    }
    settings_json = json.dumps(settings, ensure_ascii=False)
    return f"""<!doctype html><html><head><meta charset='utf-8'><title>platforms-tv-{frame_key}</title>
    <style>html,body{{margin:0;padding:0;background:transparent;overflow:hidden}}
    .tradingview-widget-container{{width:100%;height:330px}}</style></head>
    <body><div class='tradingview-widget-container'><div class='tradingview-widget-container__widget'></div>
    <script type='text/javascript' src='https://s3.tradingview.com/external-embedding/embed-widget-technical-analysis.js' async>
    {settings_json}
    </script></div></body></html>"""


heartbeat_path = resolve_path(CFG, CFG["storage"]["heartbeat_path"])
visual_status_path = resolve_path(CFG, CFG.get("visual_reader", {}).get("status_path", "data/visual_reader_status.json"))
calibration_path = resolve_path(CFG, CFG.get("visual_reader", {}).get("calibration_path", "config/gauge_calibration.json"))
capture_dir = resolve_path(CFG, CFG.get("visual_reader", {}).get("capture_dir", "data/visual_reader/captures"))
heartbeat = read_json(heartbeat_path)
visual_status = read_json(visual_status_path)
calibration = read_json(calibration_path)
visual_frames = visual_status.get("frames", {}) if isinstance(visual_status.get("frames"), dict) else {}

runtime_status = heartbeat.get("status", "لم يبدأ")
reader_status = visual_status.get("status", "لم يبدأ")
reader_updated = visual_status.get("updated_at") or visual_status.get("captured_at")
reader_age = timestamp_age(reader_updated)
ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)

health = st.columns(4, gap="medium")
health[0].metric("حالة Runtime", runtime_status)
health[1].metric("قارئ الشوكة", reader_status)
health[2].metric("معايرة الإطارات", f"{ready_calibrations} / 4")
health[3].metric("آخر دورة التقاط", reader_age)

if st.button("تحديث اللوحة الآن", type="secondary", icon="🔄"):
    st.rerun()

overview_tab, widgets_tab, capture_tab, platform_tab, logs_tab = st.tabs(
    ["نظرة عامة", "ملخصات TradingView", "الالتقاط والمعايرة", "اتصال MT5 والتنفيذ", "سجل الأحداث"]
)

with overview_tab:
    st.markdown('<div class="section-title">حالة الأطر الأربعة</div>', unsafe_allow_html=True)
    columns = st.columns(4, gap="medium")
    rows = []
    for col, frame in zip(columns, TIMEFRAMES):
        key = frame["key"]
        latest = DB.latest_reading(key)
        frame_status = visual_frames.get(key, {}) if isinstance(visual_frames, dict) else {}
        status = frame_status.get("status", "WAITING_FOR_CAPTURE")
        is_ready = status == "VISUAL_ESTIMATE" and frame_status.get("value") is not None
        value_text = f"{float(frame_status['value']):+.4f}" if is_ready else "غير متاح"
        with col:
            st.markdown('<div class="panel">', unsafe_allow_html=True)
            st.markdown(f'<div class="frame-head">{key}</div><div class="frame-sub">{frame["label_ar"]}</div>', unsafe_allow_html=True)
            if is_ready:
                st.metric("موضع الشوكة التقديري", value_text)
                st.caption(f"الثقة: {frame_status.get('confidence', '—')} · {timestamp_age(frame_status.get('source_timestamp'))}")
            else:
                st.markdown('<div class="value-empty">—</div>', unsafe_allow_html=True)
                st.caption(status)
            st.markdown(f'<div class="muted">سجل قاعدة البيانات: {latest.get("reading_id") if latest else "لا يوجد"}</div>', unsafe_allow_html=True)
            st.markdown('</div>', unsafe_allow_html=True)
        rows.append({
            "الإطار": key,
            "حالة الالتقاط": status,
            "القيمة البصرية": value_text,
            "الثقة": frame_status.get("confidence", "—"),
            "المعايرة": "مكتملة" if calibration_is_ready(calibration.get(key)) else "مطلوبة",
        })
    st.dataframe(rows, use_container_width=True, hide_index=True)

    st.markdown('<div class="section-title">سلامة النظام</div>', unsafe_allow_html=True)
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown('<div class="panel">', unsafe_allow_html=True)
        st.markdown("**محرك القرار E8**")
        st.write("مفعّل" if CFG["e8"].get("enabled", False) else "معطّل — بانتظار اعتماد القراءة البصرية")
        st.caption("لا يصدر قرارات من بيانات اصطناعية أو من إطارات غير معايرة.")
        st.markdown('</div>', unsafe_allow_html=True)
    with right:
        st.markdown('<div class="panel">', unsafe_allow_html=True)
        st.markdown("**خبير التنفيذ MIR8**")
        st.write("التنفيذ الحي غير مفعّل")
        st.caption("لا توجد أوامر تداول حي في هذه الحزمة. قناة الأوامر الحالية غير مفعلة.")
        st.markdown('</div>', unsafe_allow_html=True)
    st.caption(
        f"الرمز: {CFG['tradingview']['symbol']} · آخر نبضة Runtime: "
        f"{heartbeat.get('heartbeat_at', 'لا توجد')} · دورة: {heartbeat.get('cycle_number', '—')}"
    )

with widgets_tab:
    st.markdown('<div class="section-title">الملخصات الفنية الأصلية في واجهة البرنامج</div>', unsafe_allow_html=True)
    st.caption(
        f"{CFG['tradingview']['symbol']} · أربعة أطر مستقلة. تُعرض Widgets كما هي، "
        "ولا يُعاد حساب التصنيف من مؤشرات بديلة."
    )
    for start in (0, 2):
        row = st.columns(2, gap="large")
        for col, frame in zip(row, TIMEFRAMES[start:start + 2]):
            with col:
                key = frame["key"]
                st.markdown(
                    f'<div class="panel"><div class="frame-head">{key} · {frame["label_ar"]}</div>'
                    '<div class="frame-sub">TradingView Technical Analysis</div></div>',
                    unsafe_allow_html=True,
                )
                components.html(
                    widget_html(
                        CFG["tradingview"]["symbol"],
                        frame["widget_interval"],
                        CFG["tradingview"].get("color_theme", "dark"),
                        bool(CFG["tradingview"].get("transparent", False)),
                        key,
                    ),
                    height=340,
                    scrolling=False,
                )
                state = visual_frames.get(key, {})
                if state.get("status") == "VISUAL_ESTIMATE" and state.get("value") is not None:
                    st.metric("موضع الشوكة المقدر من الصورة", f"{float(state['value']):+.4f}")
                    st.caption(
                        f"ثقة الكشف {state.get('confidence', '—')} · "
                        f"وقت الصورة {timestamp_age(state.get('source_timestamp'))} · تقدير بصري فقط"
                    )
                else:
                    st.info(f"قراءة الشوكة لهذا الإطار: {state.get('status', 'لم يبدأ الالتقاط')} — لا توجد قيمة معتمدة.")

with capture_tab:
    st.markdown('<div class="section-title">مركز الالتقاط والمعايرة</div>', unsafe_allow_html=True)
    status_cols = st.columns(3, gap="medium")
    status_cols[0].metric("حالة الالتقاط", reader_status)
    status_cols[1].metric("آخر تحديث", reader_age)
    status_cols[2].metric("معايرات مكتملة", f"{ready_calibrations}/4")
    st.caption(
        "يستخدم القارئ Playwright عبر CDP لالتقاط جسم iframe المرئي لكل ملخص. "
        "لا يقرأ DOM الداخلي المعزول لدى TradingView ولا يستخرج رقماً من API."
    )
    if visual_status.get("reason"):
        st.info(visual_status["reason"])

    preview_cols = st.columns(2, gap="large")
    for index, frame in enumerate(TIMEFRAMES):
        key = frame["key"]
        frame_state = visual_frames.get(key, {})
        image_path_raw = frame_state.get("image_path")
        image_path = Path(image_path_raw) if image_path_raw else capture_dir / f"{key}_latest.png"
        with preview_cols[index % 2]:
            with st.container(border=True):
                st.markdown(f"**{key} · {frame['label_ar']}**")
                if image_path.is_file():
                    st.image(str(image_path), caption=f"آخر صورة ملتقطة للإطار {key}", use_container_width=True)
                else:
                    st.info("لا توجد صورة محفوظة لهذا الإطار حتى الآن.")
                status = frame_state.get("status", "WAITING_FOR_CAPTURE")
                if status == "VISUAL_ESTIMATE" and frame_state.get("value") is not None:
                    st.metric("موضع الشوكة التقديري", f"{float(frame_state['value']):+.4f}")
                    st.caption(f"الثقة {frame_state.get('confidence', '—')} · {timestamp_age(frame_state.get('source_timestamp'))}")
                else:
                    st.caption(f"حالة الكاشف: {status}")
                st.caption("المعايرة: مكتملة" if calibration_is_ready(calibration.get(key)) else "المعايرة: مطلوبة")

    all_snapshots_exist = all((capture_dir / f"{key}_latest.png").is_file() for key in FRAME_KEYS)
    action_col1, action_col2 = st.columns(2, gap="medium")
    with action_col1:
        if st.button("فتح أداة معايرة الشوكات", type="primary", disabled=not all_snapshots_exist, use_container_width=True):
            if os.name != "nt":
                st.error("أداة المعايرة الرسومية مدعومة على Windows فقط.")
            else:
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                executable = str(pythonw if pythonw.exists() else Path(sys.executable))
                try:
                    subprocess.Popen(
                        [executable, "-m", "platforms.visual_calibrator"],
                        cwd=str(ROOT),
                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                    )
                    st.success("تم فتح أداة المعايرة في نافذة مستقلة. اختر لكل إطار: المحور ثم −1 ثم +1.")
                except OSError as exc:
                    st.error(f"تعذر تشغيل أداة المعايرة: {exc}")
    with action_col2:
        if st.button("فتح مجلد صور الالتقاط", type="secondary", disabled=not capture_dir.exists(), use_container_width=True):
            if os.name == "nt":
                try:
                    os.startfile(str(capture_dir))  # type: ignore[attr-defined]
                except OSError as exc:
                    st.error(f"تعذر فتح المجلد: {exc}")
            else:
                st.code(str(capture_dir))

    st.markdown('<div class="panel">', unsafe_allow_html=True)
    st.markdown("**قواعد قبول القراءة**")
    st.markdown(
        "- لكل إطار معايرة مستقلة، ولا يُستخدم ضبط إطار آخر بديلاً عنه.\n"
        "- عند غياب الشوكة أو التباسها أو انخفاض الثقة تظهر حالة غير متاحة، لا رقم مخمّن.\n"
        "- القيم الناتجة تقدير بصري لموضع الشوكة، وليست قيمة TradingView رسمية.\n"
        "- لا تُسلّم هذه القيم إلى E8 أو التداول قبل اختبار الصور الحقيقية ومراجعة دقتها."
    )
    st.markdown('</div>', unsafe_allow_html=True)

with platform_tab:
    st.markdown('<div class="section-title">فحص الطرفية المخصصة — قراءة فقط</div>', unsafe_allow_html=True)
    st.caption("هذا الفحص لا يرسل أوامر ولا يفتح أو يغلق صفقات ولا يتحكم بطرفيات أخرى.")
    mt5_cfg = CFG["mt5"]
    st.write({
        "مسار الطرفية المحدد": mt5_cfg.get("terminal_exe") or "غير محدد",
        "الخادم المتوقع": mt5_cfg.get("expected_server") or "غير محدد",
        "رقم الحساب المتوقع": mt5_cfg.get("expected_login") or "غير محدد",
        "وضع التشغيل المنفصل": bool(mt5_cfg.get("portable_mode", False)),
    })
    if st.button("فحص اتصال MT5 المخصص", type="secondary"):
        st.session_state["mt5_readonly_result"] = inspect_dedicated_terminal(
            mt5_cfg.get("terminal_exe", ""),
            mt5_cfg.get("expected_server", ""),
            int(mt5_cfg.get("expected_login", 0) or 0),
            bool(mt5_cfg.get("portable_mode", False)),
        )
    if "mt5_readonly_result" in st.session_state:
        result = st.session_state["mt5_readonly_result"]
        if result.get("status") == "CONNECTED_READ_ONLY":
            st.success(result.get("reason", "تم التحقق من الاتصال للقراءة فقط"))
        else:
            st.warning(f"{result.get('status')}: {result.get('reason')}")
        st.json(result)
    else:
        st.info("لم يجرِ فحص MT5 بعد. الإعدادات الافتراضية لا تتصل بأي حساب تلقائياً.")

    st.markdown('<div class="section-title">حواجز التنفيذ</div>', unsafe_allow_html=True)
    st.dataframe([
        {"الوظيفة": "E8", "الحالة": "مفعّل" if CFG["e8"].get("enabled", False) else "معطّل"},
        {"الوظيفة": "MIR8 execution", "الحالة": "غير منفّذ في هذه الحزمة"},
        {"الوظيفة": "Execution bus", "الحالة": "مفعّل" if CFG["execution"].get("execution_enabled", False) else "معطّل"},
        {"الوظيفة": "Live trading", "الحالة": "مفعّل" if CFG["execution"].get("live_trading_enabled", False) else "معطّل"},
    ], use_container_width=True, hide_index=True)
    st.error("لا تستخدم النسخة الحالية للتداول الحي. لم يُتحقق من إعدادات حساب الوسيط أو مواصفات الرمز أو MIR8 على MT5.")

with logs_tab:
    st.markdown('<div class="section-title">آخر أحداث النظام</div>', unsafe_allow_html=True)
    events = DB.recent_audit(40)
    if events:
        st.dataframe([
            {
                "الوقت": event["created_at"],
                "المكوّن": event["component"],
                "الحالة": event["status"],
                "التفصيل": event["reason"],
            }
            for event in events
        ], use_container_width=True, hide_index=True)
    else:
        st.info("لا توجد أحداث تشغيل مسجلة بعد.")

st.divider()
st.caption(
    "برنامج المنصات مستقل عن مرصاد في الملفات والعمليات وقاعدة البيانات والطرفية. "
    "عرض TradingView هو المصدر المرئي للملخصات، وقراءة الشوكة تقدير بصري يحتاج معايرة واختباراً منفصلين."
)
