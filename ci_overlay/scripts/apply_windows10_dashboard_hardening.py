from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "_ci_source"


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected one source anchor, found {count}")
    return text.replace(old, new, 1)


def patch_dashboard() -> None:
    path = SRC / "ui" / "dashboard.py"
    source = path.read_text(encoding="utf-8")

    source = replace_once(
        source,
        '    [data-testid="stTabs"] button { font-size: .98rem; }\n',
        '    [data-testid="stTabs"] button { font-size: .98rem; font-weight: 650; }\n'
        '    [data-testid="stTable"] { overflow-x: auto; }\n'
        '    [data-testid="stTable"] table { min-width: 100%; font-size: .76rem; }\n'
        '    [data-testid="stTable"] th, [data-testid="stTable"] td { padding: .34rem .42rem; white-space: normal; }\n'
        '    [data-testid="stMetric"] { box-shadow: 0 5px 16px rgba(0,0,0,.12); }\n',
        "dashboard compact table styling",
    )
    source = replace_once(
        source,
        '    .frame-sub { color:#9db1c6; font-size:.82rem; margin-bottom:8px; }\n',
        '    .frame-sub { color:#9db1c6; font-size:.82rem; margin-bottom:8px; }\n'
        '    .dashboard-kicker { color:#7fb5df; font-size:.78rem; font-weight:750; letter-spacing:.04em; margin-bottom:5px; }\n'
        '    .dashboard-intro { color:#a9bdd2; font-size:.88rem; line-height:1.65; margin:0 0 12px; }\n',
        "dashboard executive header styling",
    )
    source = replace_once(
        source,
        '        "الإطار": frame_key, "رقم الشوكة": value_text, "التصنيف": rating_text,\n'
        '        "الموضع": position_text, "الثقة": confidence, "عمر آخر قراءة": age_text,\n'
        '        "حالة القراءة": status_text,\n',
        '        "القيمة التقديرية": value_text, "التصنيف": rating_text,\n'
        '        "موضع الإبرة": position_text, "الثقة": confidence, "العمر": age_text,\n'
        '        "حالة القراءة": status_text,\n',
        "compact per-widget reading table",
    )
    source = replace_once(
        source,
        '    st.caption(f"آخر معرّف قراءة صالح: {stored.get(\'reading_id\') if stored else \'لا توجد قراءة حديثة\'}")\n'
        '    st.caption("تُحلّل صورة الملخص في الذاكرة فقط ثم تُحرّر؛ لا يُحتفظ بملفات PNG على القرص.")\n',
        '    st.caption(f"معرّف القراءة: {stored.get(\'reading_id\') if stored else \'لا توجد قراءة حديثة\'}")\n'
        '    st.caption("الالتقاط بصري من الملخص داخل اللوحة؛ تُحلّل الصورة في الذاكرة ثم تُحرّر دون حفظ PNG.")\n',
        "per-widget memory-only note",
    )

    kpi_function = '''@st.fragment(run_every=2.0)
def render_executive_kpis() -> None:
    """Refresh compact summary cards without reloading TradingView widget iframes."""
    current_status = read_json(visual_status_path)
    current_frames = current_status.get("frames", {})
    valid_rows = []
    calibrated_count = 0
    stable_current = 0
    for frame_key in FRAME_KEYS:
        if calibration_is_ready(current_calibration_state().get(frame_key)):
            calibrated_count += 1
        latest = DB.latest_reading(frame_key)
        row = current_db_reading(frame_key, latest)
        if row:
            valid_rows.append(row)
        frame_state = current_frames.get(frame_key, {}) if isinstance(current_frames, dict) else {}
        if (frame_state_is_accepted(frame_key, frame_state) and row
                and frame_state.get("reading_id") == row.get("reading_id")):
            stable_current += 1
    strong_buy = sum(item.get("rating") == "STRONG_BUY" for item in valid_rows)
    strong_sell = sum(item.get("rating") == "STRONG_SELL" for item in valid_rows)
    cards = st.columns(4, gap="medium")
    cards[0].metric("قراءات حديثة وصالحة", f"{len(valid_rows)} / 4")
    cards[1].metric("شراء قوي", str(strong_buy))
    cards[2].metric("بيع قوي", str(strong_sell))
    cards[3].metric("معايرات مكتملة", f"{calibrated_count} / 4")
    st.caption(f"العينات المستقرة المطابقة حاليًا: {stable_current} من 4 · لا تُحتسب القراءة القديمة أو غير المعايرة.")


'''
    source = replace_once(
        source,
        "# The compact health strip refreshes independently of the selected tab.\n",
        kpi_function + "# The compact health strip refreshes independently of the selected tab.\n",
        "executive KPI fragment insertion",
    )
    source = replace_once(
        source,
        '["ملخصات TradingView", "نظرة عامة", "الالتقاط والمعايرة", "اتصال MT5 والتنفيذ", "سجل الأحداث"]',
        '["الملخص التنفيذي", "تفاصيل النظام", "المعايرة والالتقاط", "اتصال MT5", "سجل الأحداث"]',
        "dashboard tab order",
    )

    start_marker = "with widgets_tab:\n"
    end_marker = "\nwith capture_tab:\n"
    start = source.find(start_marker)
    end = source.find(end_marker, start + len(start_marker))
    if start < 0 or end < 0:
        raise RuntimeError("Executive dashboard: could not locate the current TradingView tab block.")
    new_block = '''with widgets_tab:
    st.markdown('<div class="dashboard-kicker">PLATFORMS · BTC / BINANCE</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">الملخص التنفيذي — قراءات الأطر الأربعة</div>', unsafe_allow_html=True)
    st.markdown(
        '<p class="dashboard-intro">تظهر هنا الملخصات الأصلية داخل لوحة برنامج المنصات، '
        'ويعرض الجدول أسفل كل ملخص تقدير موضع الشوكة المستخرج بصريًا بعد معايرة الإطار. '
        'كل إطار مستقل، ولا تُستبدل القراءة بمصدر أو مؤشر آخر.</p>',
        unsafe_allow_html=True,
    )
    render_executive_kpis()
    for start in (0, 2):
        row = st.columns(2, gap="large")
        for col, frame in zip(row, TIMEFRAMES[start:start + 2]):
            with col:
                key = frame["key"]
                with st.container(border=True):
                    st.markdown(
                        f'<div class="frame-head">{key} · {frame["label_ar"]}</div>'
                        '<div class="frame-sub">ملخص TradingView الفني — قراءة مستقلة لهذا الإطار</div>',
                        unsafe_allow_html=True,
                    )
                    components.html(
                        technical_analysis_widget_html(
                            CFG["tradingview"]["symbol"],
                            frame["widget_interval"],
                            CFG["tradingview"].get("color_theme", "dark"),
                            bool(CFG["tradingview"].get("transparent", False)),
                            CFG["tradingview"].get("locale", "en"),
                            key,
                        ),
                        height=340,
                        scrolling=False,
                    )
                    render_frame_reading_table(key, frame["label_ar"])
                    st.caption("القيمة المعروضة تقدير بصري لموضع الإبرة على تدريج العداد، وليست قيمة رقمية صادرة من TradingView.")
'''
    source = source[:start] + new_block + source[end:]
    path.write_text(source, encoding="utf-8")


def patch_runtime() -> None:
    path = SRC / "platforms" / "runtime.py"
    source = path.read_text(encoding="utf-8")
    class_start = source.find("class RuntimeLock:")
    run_start = source.find("def run() -> None:", class_start)
    if class_start < 0 or run_start < 0:
        raise RuntimeError("Runtime lock class or run() function was not found.")
    class_block = '''class RuntimeLock:
    """Small cross-platform exclusive lock with ownership-safe cleanup."""

    def __init__(self, path: Path):
        self.path = path
        self.fd: int | None = None
        self.pid = os.getpid()

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        self.fd = fd
        try:
            payload = str(self.pid).encode("ascii")
            written = os.write(fd, payload)
            if written != len(payload):
                raise OSError("Could not write the complete Runtime lock owner PID.")
            os.fsync(fd)
            return True
        except Exception:
            try:
                os.close(fd)
            finally:
                self.fd = None
                try:
                    self.path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def release(self) -> None:
        if self.fd is None:
            return
        fd, self.fd = self.fd, None
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            current_owner = self.path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return
        if current_owner == str(self.pid):
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


'''
    source = source[:class_start] + class_block + source[run_start:]
    run_start = source.find("def run() -> None:")
    main_start = source.find('\n\nif __name__ == "__main__":', run_start)
    if main_start < 0:
        raise RuntimeError("Runtime __main__ anchor was not found.")
    run_block = '''def run() -> None:
    cfg = load_config()
    root = Path(cfg["_root"])
    db_path = resolve_path(cfg, cfg["storage"]["database_path"])
    heartbeat_path = resolve_path(cfg, cfg["storage"]["heartbeat_path"])
    lock = RuntimeLock(root / "data" / "platforms_runtime.lock")
    if not lock.acquire():
        raise SystemExit("PlatformsRuntime is already running. Check the PID before removing a stale lock.")

    # Release the lock even if DB or Runtime initialization fails.
    try:
        db = PlatformsDB(db_path)
        max_reading_age = float(cfg.get("visual_reader", {}).get("max_capture_age_seconds", 12.0))
        e8 = E8DecisionEngine(db, enabled=bool(cfg.get("e8", {}).get("enabled", False)), max_reading_age_seconds=max_reading_age)
        stop_request = root / "data" / "stop_runtime.request"
        stop_requested = False

        def request_stop(_sig, _frame):
            nonlocal stop_requested
            stop_requested = True

        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, request_stop)

        cycle = 0
        last_audited_signature = None
        frame_keys = ("1m", "5m", "15m", "1h")
        while not stop_requested:
            if stop_request.exists():
                stop_request.unlink(missing_ok=True)
                break
            cycle += 1
            cycle_id = f"cycle_{uuid.uuid4().hex}"
            current = {timeframe: db.latest_reading(timeframe) for timeframe in frame_keys}
            e8_results = {timeframe: e8.process(current.get(timeframe)) for timeframe in frame_keys}
            source_health = {}
            for timeframe, reading in current.items():
                fresh, age, age_reason = source_timestamp_is_fresh(
                    reading.get("source_timestamp") if reading else None, max_reading_age
                )
                valid = bool(
                    reading
                    and reading.get("provider") == "PlatformsVisualNeedleReader"
                    and reading.get("verification_status") == "VISUAL_VALIDATED"
                    and reading.get("freshness_status") == "FRESH"
                    and fresh
                )
                source_health[timeframe] = {
                    "current": valid,
                    "source_age_seconds": round(age, 3) if age is not None else None,
                    "freshness_reason": age_reason,
                }
            valid_visual_frames = [key for key in frame_keys if source_health[key]["current"]]
            runtime_status = "OBSERVING" if valid_visual_frames else "WAIT_DATA_SOURCE"
            reason = (
                "Runtime is consuming the latest calibrated visual reading records shared with the four dashboard tables."
                if valid_visual_frames
                else "Waiting for a fresh, calibrated visual needle reading from the TradingView widgets."
            )
            payload = {
                "app": "PlatformsApp",
                "runtime": "PlatformsRuntime",
                "status": runtime_status,
                "reason": reason,
                "cycle_id": cycle_id,
                "cycle_number": cycle,
                "heartbeat_at": now(),
                "provider": "PlatformsVisualNeedleReader",
                "readings_received": len(valid_visual_frames),
                "readings_by_timeframe": {
                    timeframe: ({
                        "reading_id": reading.get("reading_id"),
                        "value": reading.get("value"),
                        "rating": reading.get("rating"),
                        "verification_status": reading.get("verification_status"),
                        "freshness_status": reading.get("freshness_status"),
                        **source_health[timeframe],
                    } if reading else {"status": "MISSING", **source_health[timeframe]})
                    for timeframe, reading in current.items()
                },
                "e8_enabled": e8.enabled,
                "e8_results": e8_results,
                "execution_enabled": False,
                "live_trading_enabled": False,
            }
            heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
            temp = heartbeat_path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(heartbeat_path)
            signature = json.dumps({
                "status": runtime_status,
                "valid_visual_frames": valid_visual_frames,
                "e8_results": {key: value.get("status") for key, value in e8_results.items()},
            }, sort_keys=True)
            if signature != last_audited_signature:
                db.record_audit(
                    event_id=f"evt_{uuid.uuid4().hex}",
                    component="PlatformsRuntime",
                    status=runtime_status,
                    reason=reason,
                    cycle_id=cycle_id,
                    created_at=payload["heartbeat_at"],
                    payload=payload,
                )
                last_audited_signature = signature
            time.sleep(1.0)
    finally:
        lock.release()
'''
    source = source[:run_start] + run_block + source[main_start:]
    path.write_text(source, encoding="utf-8")


def patch_windows_atomic_status_write() -> None:
    """Retry transient Windows file-sharing denials when publishing reader status."""
    path = SRC / "platforms" / "visual_reader.py"
    source = path.read_text(encoding="utf-8")
    old = '''def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
'''
    new = '''def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    """Publish status atomically and tolerate transient Windows sharing violations."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        # Windows may briefly deny replacement while Streamlit has the status file
        # open for a read. Retrying preserves atomic publication without exposing
        # partially-written JSON or weakening the reader's fail-closed policy.
        for attempt in range(7):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                if attempt >= 6:
                    raise
                time.sleep(min(0.025 * (2 ** attempt), 0.4))
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
'''
    if source.count(old) != 1:
        raise RuntimeError(f"visual_reader.atomic_json anchor mismatch: {source.count(old)}")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")


def patch_chrome_install_detection() -> None:
    """Recognize both machine-wide and per-user Google Chrome installations."""
    path = SRC / "Start_Platforms.ps1"
    source = path.read_text(encoding="utf-8-sig")
    marker = "$ChromeCandidates = @("
    candidate = "(Join-Path $env:LOCALAPPDATA 'Google\\Chrome\\Application\\chrome.exe')"
    if candidate not in source:
        source = replace_once(
            source,
            marker,
            marker + "\n    " + candidate,
            "per-user Google Chrome installation path",
        )
    path.write_text(source, encoding="utf-8")


def patch_windows_powershell_encoding() -> None:
    """Windows PowerShell 5.1 needs a BOM to decode UTF-8 Arabic script files."""
    for name in ("Start_Platforms.ps1", "Stop_Platforms.ps1"):
        path = SRC / name
        text = path.read_text(encoding="utf-8-sig")
        path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))


def patch_version_and_requirements() -> None:
    requirements = SRC / "requirements.txt"
    requirements.write_text(
        "# Versions pinned to the tested Windows build.\n"
        "streamlit==1.68.0\n"
        "playwright==1.66.1\n"
        "numpy==2.5.5\n"
        "opencv-python-headless==4.14.0.94\n"
        "pillow==12.3.0\n",
        encoding="utf-8",
    )
    config = SRC / "config" / "platforms.toml"
    config_text = config.read_text(encoding="utf-8")
    config_text = replace_once(config_text, 'version = "0.1.15-alpha"', 'version = "0.1.16-alpha"', "application version")
    config.write_text(config_text, encoding="utf-8")
    (SRC / "VERSION").write_text("0.1.16-alpha\n", encoding="utf-8")

    readme = SRC / "README_AR.md"
    readme_text = readme.read_text(encoding="utf-8").replace("0.1.15-alpha", "0.1.16-alpha")
    old_tabs = "واجهة مستقلة باستخدام Streamlit، مقسمة إلى خمس تبويبات: نظرة عامة، ملخصات TradingView، الالتقاط والمعايرة، اتصال MT5 والتنفيذ، وسجل الأحداث."
    new_tabs = "واجهة مستقلة باستخدام Streamlit، مقسمة إلى خمس تبويبات: الملخص التنفيذي، تفاصيل النظام، المعايرة والالتقاط، اتصال MT5، وسجل الأحداث. تعرض الصفحة الأولى ملخصات TradingView الأربعة في شبكة 2×2، مع جدول قراءة مستقل تحت كل عداد."
    if readme_text.count(old_tabs) != 1:
        raise RuntimeError("README_AR dashboard tab description anchor mismatch.")
    readme_text = readme_text.replace(old_tabs, new_tabs, 1)
    readme_text += (
        "\n\n## تحديث لوحة التحكم وتوافق بيئة Windows\n\n"
        "- أصبحت صفحة الملخص التنفيذي هي الصفحة الأولى، وتعرض أربعة ملخصات TradingView الأصلية في شبكة 2×2، "
        "ويظل جدول القراءة المستقلة أسفل كل إطار.\n"
        "- تتحدث بطاقات الحالة دون إعادة تحميل Widgets، وتُحجب القراءات التي لا تحقق شروط المعايرة والحداثة والثبات.\n"
        "- تم تثبيت إصدارات الاعتماديات لمنع تغير بيئة التثبيت تلقائيًا بين تشغيل وآخر.\n"
        "- الحد الأدنى Python 3.11 x64؛ يوصى بـ Python 3.12 x64 على Windows 10.\n"
        "- يلزم اختبار بدء التشغيل ومعايرة الإطارات على جهاز Windows 10 الفعلي قبل الاعتماد النهائي.\n"
    )
    readme.write_text(readme_text, encoding="utf-8")

    changelog = SRC / "CHANGELOG.md"
    changelog_text = changelog.read_text(encoding="utf-8")
    entry = (
        "## 0.1.16-alpha — لوحة تنفيذية وتحصين Runtime لويندوز\n\n"
        "- جعل الملخص التنفيذي الصفحة الأولى مع شبكة 2×2 للملخصات الأصلية وجداول القراءات التابعة لكل إطار.\n"
        "- إضافة بطاقات إحصائية مستقلة تتحدث دون إعادة تحميل إطارات TradingView.\n"
        "- ضغط أعمدة جداول القراءة لتناسب بطاقات العرض وتقليل الالتفاف الأفقي.\n"
        "- إصلاح تنظيف قفل Runtime عند فشل تهيئة قاعدة البيانات، ومنع حذف قفل لا يملكه هذا التشغيل.\n"
        "- تثبيت إصدارات الاعتماديات التي اجتازت تشغيل Windows CI السابق.\n\n"
    )
    changelog.write_text(entry + changelog_text, encoding="utf-8")

    verification_path = SRC / "docs" / "BUILD_VERIFICATION.txt"
    verification_lines = verification_path.read_text(encoding="utf-8-sig").splitlines()
    if not verification_lines:
        raise RuntimeError("BUILD_VERIFICATION.txt is empty.")
    verification_lines[0] = "PlatformsApp 0.1.16-alpha — Windows release verification"
    verification_path.write_text("\n".join(verification_lines) + "\n", encoding="utf-8")

    packager = ROOT / "ci_overlay" / "scripts" / "package_release.py"
    packager_text = packager.read_text(encoding="utf-8")
    updated_packager, version_matches = re.subn(
        r'VERSION = "0\\.1\\.(?:13|15)-alpha"',
        'VERSION = "0.1.16-alpha"',
        packager_text,
        count=1,
    )
    if version_matches != 1:
        raise RuntimeError(
            "release packager version anchor mismatch: "
            "expected one legacy 0.1.13-alpha or 0.1.15-alpha declaration"
        )
    packager_text = updated_packager
    packager_text = replace_once(
        packager_text,
        '"tabs": ["نظرة عامة", "ملخصات TradingView", "الالتقاط والمعايرة", "اتصال MT5 والتنفيذ", "سجل الأحداث"],',
        '"tabs": ["الملخص التنفيذي", "تفاصيل النظام", "المعايرة والالتقاط", "اتصال MT5", "سجل الأحداث"],',
        "release manifest dashboard tabs",
    )
    meta_anchor = '        "platform": "Windows x64 compatible",'
    packager_text = replace_once(
        packager_text,
        meta_anchor,
        meta_anchor + '\n            "target_os": "Windows 10 x64",'
        + '\n            "ci_os_baseline": "Windows Server 2022; compatibility proxy, not direct Windows 10 validation",'
        + '\n            "user_desktop_validation": "pending on target Windows 10 device",',
        "Windows target metadata",
    )
    packager.write_text(packager_text, encoding="utf-8")


def main() -> None:
    if not SRC.is_dir():
        raise SystemExit(f"Missing assembled application source: {SRC}")
    patch_dashboard()
    patch_runtime()
    patch_windows_atomic_status_write()
    patch_chrome_install_detection()
    patch_windows_powershell_encoding()
    patch_version_and_requirements()
    compile(
        (SRC / "ui" / "dashboard.py").read_text(encoding="utf-8"),
        str(SRC / "ui" / "dashboard.py"),
        "exec",
    )
    compile(
        (SRC / "platforms" / "runtime.py").read_text(encoding="utf-8"),
        str(SRC / "platforms" / "runtime.py"),
        "exec",
    )
    print("Windows/Executive dashboard hardening overlay applied and compiled.")


if __name__ == "__main__":
    main()
