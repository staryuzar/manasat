from __future__ import annotations

import shutil
from pathlib import Path

root = Path.cwd()
source_root = root / "_ci_source"
dashboard_path = source_root / "ui" / "dashboard.py"
config_path = source_root / "config" / "platforms.toml"
readme_path = source_root / "README_AR.md"
version_path = source_root / "VERSION"
module_source = root / "ci_overlay" / "platforms" / "github_market_summary.py"
module_target = source_root / "platforms" / "github_market_summary.py"

if not module_source.is_file():
    raise SystemExit(f"Missing GitHub market summary reader: {module_source}")
shutil.copy2(module_source, module_target)

dashboard = dashboard_path.read_text(encoding="utf-8")
import_anchor = "from platforms.mt5_readonly import inspect_dedicated_terminal\n"
import_line = "from platforms.github_market_summary import MarketSummaryError, eligible_sources, fetch_summary\n"
if import_line not in dashboard:
    if dashboard.count(import_anchor) != 1:
        raise RuntimeError("Could not locate unique dashboard import anchor.")
    dashboard = dashboard.replace(import_anchor, import_anchor + import_line, 1)

tabs_old = '''widgets_tab, overview_tab, capture_tab, platform_tab, logs_tab = st.tabs(
    ["ملخصات TradingView", "نظرة عامة", "الالتقاط والمعايرة", "اتصال MT5 والتنفيذ", "سجل الأحداث"]
)
'''
tabs_new = '''widgets_tab, market_tab, overview_tab, capture_tab, platform_tab, logs_tab = st.tabs(
    ["ملخصات TradingView", "مصادر السوق من GitHub", "نظرة عامة", "الالتقاط والمعايرة", "اتصال MT5 والتنفيذ", "سجل الأحداث"]
)
'''
if tabs_new not in dashboard:
    if dashboard.count(tabs_old) != 1:
        raise RuntimeError("Could not locate unique dashboard tabs anchor.")
    dashboard = dashboard.replace(tabs_old, tabs_new, 1)

market_ui = r'''
with market_tab:
    st.markdown('<div class="section-title">ملخص مصادر السوق المنشور على GitHub</div>', unsafe_allow_html=True)
    st.caption(
        "هذه البيانات بحثية وسياقية فقط. البرنامج يقرأ ملف JSON واحدًا من GitHub؛ "
        "ولا يفتح مواقع المصادر ولا يرسل أي أوامر تداول."
    )

    @st.fragment(run_every=min(25.0, max(5.0, float(CFG.get("market_summary", {}).get("refresh_interval_seconds", 10.0)))))
    def render_github_market_summary() -> None:
        market_cfg = CFG.get("market_summary", {})
        if not market_cfg.get("enabled", True):
            st.info("قارئ ملخص GitHub معطّل من الإعدادات.")
            return
        summary_url = str(market_cfg.get("summary_url", "")).strip()
        if not summary_url:
            st.error("لم يتم تحديد رابط ملخص GitHub.")
            return
        try:
            snapshot = fetch_summary(summary_url, timeout_seconds=float(market_cfg.get("timeout_seconds", 5.0)))
        except MarketSummaryError as exc:
            st.warning(str(exc))
            st.caption("لا تُعرض أي لقطة قديمة عند انتهاء الصلاحية أو فشل التحقق.")
            return

        generated = snapshot.get("generated_at_utc", "—")
        expires = snapshot.get("expires_at_utc", "—")
        overview = st.columns(4, gap="medium")
        overview[0].metric("المصادر المجمعة", str(snapshot.get("source_count", 0)))
        overview[1].metric("مصادر مؤهلة", str(snapshot.get("eligible_source_count", 0)))
        overview[2].metric("صلاحية اللقطة", f"{snapshot.get('ttl_seconds', 0)} ثانية")
        overview[3].metric("معرّف اللقطة", str(snapshot.get("snapshot_id", "—"))[:8])
        st.caption(f"تجهيز اللقطة UTC: {generated} · تنتهي UTC: {expires}")

        market_specs = (
            ("BTC", "Bitcoin / BTC"),
            ("XAUUSD", "XAUUSD / الذهب — حسب نطاق المصدر"),
            ("COMEX_GC_MGC", "عقود الذهب COMEX / GC وMGC"),
            ("OTHER", "مصادر أخرى"),
        )
        for market_key, market_label in market_specs:
            records = eligible_sources(snapshot, market_key)
            with st.expander(f"{market_label} — {len(records)} مصدر مؤهل", expanded=(market_key in {"BTC", "XAUUSD"})):
                if not records:
                    st.info("لا توجد بيانات مؤهلة لهذا التصنيف في هذه اللقطة.")
                    continue
                for source in records:
                    st.markdown(f"**{source.get('provider') or source.get('source_id')}**")
                    st.caption(
                        f"الحالة: {source.get('status', '—')} · "
                        f"التقاط GitHub UTC: {source.get('captured_at_utc', '—')} · "
                        f"وقت المصدر UTC: {source.get('source_as_of_hint') or 'لم يقدمه المصدر'}"
                    )
                    metrics = []
                    for metric in source.get("metrics", []):
                        if not isinstance(metric, dict) or "value" not in metric:
                            continue
                        metrics.append({
                            "البيان": metric.get("field", metric.get("raw_key", "—")),
                            "القيمة": metric.get("value"),
                            "الوحدة": metric.get("unit", "—"),
                            "الإطار": metric.get("timeframe", "—"),
                        })
                    if metrics:
                        st.dataframe(metrics, use_container_width=True, hide_index=True)
                    if source.get("instrument_scope"):
                        st.caption(f"نطاق القياس: {source['instrument_scope']}")
                    if source.get("notes"):
                        st.caption(str(source["notes"]))

        all_sources = snapshot.get("sources", [])
        excluded = [
            source for source in all_sources
            if not source.get("quality", {}).get("downstream_eligible")
        ]
        with st.expander(f"مصادر لم تجتز فحص جودة البيانات — {len(excluded)}"):
            if excluded:
                st.dataframe([
                    {
                        "المصدر": item.get("provider", item.get("source_id", "—")),
                        "الحالة": item.get("status", "—"),
                        "ملاحظة": item.get("notes", "لا توجد حقول سوق عامة مؤكدة"),
                    }
                    for item in excluded
                ], use_container_width=True, hide_index=True)
            else:
                st.success("جميع المصادر في هذه اللقطة لديها حقول سوق مؤهلة.")

    render_github_market_summary()

'''

if "with market_tab:" not in dashboard:
    overview_anchor = "with overview_tab:\n"
    if dashboard.count(overview_anchor) != 1:
        raise RuntimeError("Could not locate unique overview tab anchor.")
    dashboard = dashboard.replace(overview_anchor, market_ui + overview_anchor, 1)

dashboard_path.write_text(dashboard, encoding="utf-8")

config = config_path.read_text(encoding="utf-8")
config = config.replace('version = "0.1.14-alpha"', 'version = "0.1.15-alpha"', 1)
if "[market_summary]" not in config:
    config += '''

[market_summary]
enabled = true
summary_url = "https://raw.githubusercontent.com/staryuzar/manasat/market-data-live/latest_summary.json"
refresh_interval_seconds = 10.0
timeout_seconds = 5.0
# البحث فقط: لا يربط الملخص بمحرك E8 أو قناة التنفيذ.
'''
config_path.write_text(config, encoding="utf-8")
version_path.write_text("0.1.15-alpha\n", encoding="utf-8")

# The earlier recovery overlay intentionally upgrades 0.1.13 to 0.1.14.
# Upgrade the packager only after that compatibility-sensitive step has run.
packager_path = root / "ci_overlay" / "scripts" / "package_release.py"
packager = packager_path.read_text(encoding="utf-8")
if 'VERSION = "0.1.14-alpha"' not in packager:
    raise RuntimeError("Expected post-recovery packager version 0.1.14-alpha.")
packager = packager.replace('VERSION = "0.1.14-alpha"', 'VERSION = "0.1.15-alpha"', 1)
packager_path.write_text(packager, encoding="utf-8")

readme = readme_path.read_text(encoding="utf-8")
readme = readme.replace("0.1.14-alpha", "0.1.15-alpha")
summary_section = """## ملخص مصادر السوق من GitHub — 0.1.15-alpha

تضيف هذه الحزمة تبويب «مصادر السوق من GitHub». يقرأ القارئ ملف latest_summary.json فقط من عنوان GitHub Raw محدد في إعدادات market_summary، ولا يتصفح مواقع المصادر ولا ينفذ طلبات مباشرة إلى مزودي السوق.

- يتطلب القارئ مخطط PlatformsApp الصحيح، ووقت إنشاء وانتهاء، وصلاحية لا تتجاوز 30 ثانية، وتطابق بصمة SHA-256.
- يُرفض الملخص المنتهي أو المتلاعب به، ولا يعرض التطبيق نسخة قديمة بديلة.
- تُعرض BTC وXAUUSD وعقود COMEX GC/MGC في مجموعات منفصلة، مع حجب المصادر التي لم تقدم حقول سوق قابلة للتحقق.
- الملخصات بحثية فقط ولا تدخل في E8 أو MIR8 أو قناة التنفيذ.

تحديث GitHub Actions المجدول لا يضمن استمرارية 30 ثانية على مدار الساعة؛ فترة الجدولة الأساسية خمس دقائق، ويظل قبول البيانات محكومًا بوقت انتهاء اللقطة. لا تعتبر اللقطة المنتهية بيانات حية.

"""
if "## ملخص مصادر السوق من GitHub" not in readme:
    insertion = "## ما لا تفعله هذه النسخة\n"
    if readme.count(insertion) != 1:
        raise RuntimeError("Could not locate unique README limitations section.")
    readme = readme.replace(insertion, summary_section + insertion, 1)
readme_path.write_text(readme, encoding="utf-8")

build_doc = source_root / "docs" / "BUILD_VERIFICATION.txt"
build_doc.write_text("""PlatformsApp 0.1.15-alpha — Windows release verification

The GitHub market summary reader is a research-only UI feature.
- Reads one configured GitHub Raw JSON file; it does not crawl market sites.
- Requires PlatformsApp schema identity, timestamp consistency, TTL <= 30 seconds and valid SHA-256.
- Expired or tampered summaries are rejected; no stale snapshot is displayed.
- BTC, spot XAUUSD and COMEX GC/MGC are shown in separate buckets.
- The research feed is not connected to E8, MIR8, MT5 or the execution command bus.

Windows CI still verifies the existing visual TradingView reader, local SQLite/dashboard path,
PowerShell launch scripts, unit tests, live TradingView end-to-end capture, and clean release ZIP.
Production calibration on the user's own Windows device remains a separate step.

Important scheduling limitation:
GitHub scheduled workflows have a five-minute minimum and can be delayed. A 30-second
snapshot TTL is a consumer-side expiry rule, not a physical deletion timer or a guarantee
of uninterrupted 30-second publication.
""", encoding="utf-8")

changelog = source_root / "CHANGELOG.md"
changelog_text = changelog.read_text(encoding="utf-8")
entry = """## 0.1.15-alpha — قارئ ملخص مصادر السوق من GitHub

- إضافة تبويب مستقل يقرأ ملف latest_summary.json فقط من GitHub Raw.
- التحقق من المشروع والمخطط والتوقيت ومهلة 30 ثانية وبصمة SHA-256 قبل العرض.
- رفض الملخص المنتهي أو غير السليم دون الرجوع إلى نسخة قديمة.
- فصل BTC وXAUUSD وعقود COMEX GC/MGC، وعرض المصادر المؤهلة فقط كبيانات بحثية.
- عدم ربط تغذية البحث بـE8 أو MIR8 أو MT5 أو قناة التنفيذ.

"""
if "## 0.1.15-alpha" not in changelog_text:
    changelog.write_text(entry + changelog_text, encoding="utf-8")

print("Applied GitHub market-summary reader tab and bumped PlatformsApp package to 0.1.15-alpha.")
