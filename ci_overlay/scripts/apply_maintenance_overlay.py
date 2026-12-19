from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "_ci_source"
VERSION = "0.1.17-alpha"


def replace_exact(text: str, old: str, new: str, label: str, expected: int = 1) -> str:
    count = text.count(old)
    if count != expected:
        raise RuntimeError(f"{label}: expected {expected} match(es), found {count}")
    return text.replace(old, new)


def patch_dashboard() -> None:
    path = SRC / "ui" / "dashboard.py"
    source = path.read_text(encoding="utf-8")

    source = replace_exact(
        source,
        "import streamlit.components.v1 as components\n",
        "",
        "remove deprecated Streamlit components import",
    )
    source = replace_exact(
        source,
        "components.html(\n",
        "st.iframe(\n",
        "migrate TradingView HTML embed to st.iframe",
    )
    source = replace_exact(
        source,
        "                        height=340,\n                        scrolling=False,\n",
        '                        width="stretch",\n'
        "                        height=340,\n"
        '                        alt=f"TradingView technical analysis summary {key}",\n',
        "preserve TradingView iframe sizing and accessibility label",
    )
    source = replace_exact(
        source,
        "use_container_width=True",
        'width="stretch"',
        "replace deprecated use_container_width API",
        expected=4,
    )

    if "components.html(" in source or "use_container_width" in source:
        raise RuntimeError("Deprecated Streamlit layout/embed API remains in dashboard.py.")
    if "st.iframe(" not in source:
        raise RuntimeError("TradingView iframe embed was not migrated to st.iframe.")
    compile(source, str(path), "exec")
    path.write_text(source, encoding="utf-8")


def patch_documentation() -> None:
    readme_path = SRC / "README_AR.md"
    readme = readme_path.read_text(encoding="utf-8")
    readme = readme.replace("0.1.16-alpha", VERSION)

    old_tree_line = "├─ tests/              اختبارات وحدات محلية لا تتصل بالوسيط\n"
    readme = replace_exact(
        readme,
        old_tree_line,
        "",
        "remove tests directory from packaged folder tree",
    )

    tests_heading = "## اختبارات الالتقاط والواجهة\n"
    start = readme.find(tests_heading)
    state_heading = readme.find("\n## حالة الحزمة", start)
    if start < 0 or state_heading < 0:
        raise RuntimeError("README testing section anchors not found.")
    tests_section = (
        "## اختبارات الالتقاط والواجهة\n\n"
        "- تُنفّذ اختبارات الوحدة واختبارات CDP والاختبار الحي من مستودع GitHub ضمن "
        "ci_overlay/tests/ وسير العمل .github/workflows/platformsapp-ci.yml.\n"
        "- لا يتضمن ZIP التثبيت مجلد tests/؛ ملفات الاختبار تبقى في المستودع ولا تُنسخ إلى جهاز التشغيل.\n"
        "- يتحقق سير Windows CI من الاتصال بالـWidgets واستخراج القراءة ووصولها إلى SQLite وجداول اللوحة، "
        "لكن نتيجة الاختبار لا تستبدل معايرة الإنتاج على جهاز Windows المستهدف.\n"
        "- تُنشر سجلات التشخيص غير الصورية منفصلة عن ZIP؛ لا تُضمّن صور الالتقاط أو قواعد البيانات في حزمة التثبيت.\n"
    )
    readme = readme[:start] + tests_section + readme[state_heading:]
    readme_path.write_text(readme, encoding="utf-8")

    limitations_path = SRC / "docs" / "KNOWN_LIMITATIONS_AR.md"
    limitations = limitations_path.read_text(encoding="utf-8")
    limitations = replace_exact(
        limitations,
        "# القيود الفنية المعروفة — برنامج المنصات 0.1.15-alpha",
        f"# القيود الفنية المعروفة — برنامج المنصات {VERSION}",
        "align known-limitations document version",
    )
    limitations += (
        "\n\n## توافق واجهة Streamlit\n\n"
        "تستخدم لوحة التحكم st.iframe لعرض HTML الخاص بملخصات TradingView داخل إطار معزول، "
        "وتستخدم width=stretch لعناصر الجداول والأزرار. أزيلت واجهات "
        "st.components.v1.html وuse_container_width القديمة لتجنب تحذيرات الإزالة "
        "والحفاظ على سلوك العرض بعرض الحاوية.\n"
    )
    limitations_path.write_text(limitations, encoding="utf-8")

    verification = SRC / "docs" / "BUILD_VERIFICATION.txt"
    lines = verification.read_text(encoding="utf-8-sig").splitlines()
    if not lines:
        raise RuntimeError("BUILD_VERIFICATION.txt is empty.")
    lines[0] = f"PlatformsApp {VERSION} — Windows release verification"
    verification.write_text("\n".join(lines) + "\n", encoding="utf-8")

    testing_doc = SRC / "docs" / "TESTING_AR.md"
    testing_doc.write_text(
        "# اختبارات برنامج المنصات\n\n"
        "توجد ملفات الاختبار في مستودع المصدر ضمن ci_overlay/tests/، ويشغلها "
        "GitHub Actions على Windows Server 2022 باستخدام Python 3.12 وChromium.\n\n"
        "تتضمن الاختبارات فحوص قارئ الشوكة والمعايرة والهندسة والحداثة وإعادة المحاولة "
        "والكتابة الذرية وقفل Runtime وتخطيط اللوحة والتكامل بين القراءات المرئية وE8.\n\n"
        "لا تُضمّن ملفات الاختبار داخل حزمة التثبيت؛ فهي أدوات تحقق للمصدر وليست ملفات تشغيل. "
        "كما لا تُضمّن ملفات SQLite أو سجلات CI أو صور الالتقاط في ZIP.\n\n"
        "نجاح CI على Windows Server 2022 مؤشر توافق آلي، وليس اختبار قبول على جهاز "
        "Windows 10 الفعلي أو على حساب MT5 المخصص.\n",
        encoding="utf-8",
    )

    changelog = SRC / "CHANGELOG.md"
    old_log = changelog.read_text(encoding="utf-8")
    entry = (
        f"## {VERSION} — إزالة واجهات Streamlit القديمة وتوحيد توثيق الحزمة\n\n"
        "- استبدال components.html بـ st.iframe مع الحفاظ على تضمين Widgets داخل إطارات معزولة.\n"
        "- استبدال use_container_width بـ width=stretch في الجداول وزر المعايرة.\n"
        "- تصحيح إصدار عنوان وثيقة القيود الفنية.\n"
        "- تصحيح هيكل مجلدات README وتوضيح أن الاختبارات توجد في المستودع ولا تُضمّن في ZIP.\n"
        "- إضافة docs/TESTING_AR.md لتوثيق مكان الاختبارات ونطاق تحقق CI.\n\n"
    )
    changelog.write_text(entry + old_log, encoding="utf-8")


def patch_release_version() -> None:
    config = SRC / "config" / "platforms.toml"
    config_text = config.read_text(encoding="utf-8")
    config_text = replace_exact(
        config_text,
        'version = "0.1.16-alpha"',
        f'version = "{VERSION}"',
        "update application config version",
    )
    config.write_text(config_text, encoding="utf-8")
    (SRC / "VERSION").write_text(VERSION + "\n", encoding="utf-8")

    packager = ROOT / "ci_overlay" / "scripts" / "package_release.py"
    text = packager.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'VERSION = "0\.1\.16-alpha"',
        f'VERSION = "{VERSION}"',
        text,
        count=1,
    )
    if count != 1:
        raise RuntimeError(f"release packager version bump: expected 1 match, found {count}")
    packager.write_text(updated, encoding="utf-8")


def main() -> None:
    if not SRC.is_dir():
        raise SystemExit(f"Missing assembled source directory: {SRC}")
    patch_dashboard()
    patch_documentation()
    patch_release_version()
    print(f"Maintenance overlay applied: {VERSION}; legacy Streamlit APIs removed.")


if __name__ == "__main__":
    main()
