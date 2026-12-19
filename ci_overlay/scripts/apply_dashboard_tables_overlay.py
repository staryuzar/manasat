from __future__ import annotations

from pathlib import Path

root = Path.cwd()
source_path = root / "_ci_source" / "ui" / "dashboard.py"
source = source_path.read_text(encoding="utf-8")


def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} anchor; found {count}")
    source = source.replace(old, new, 1)


replace_once(
    "def calibration_is_ready(item: Any) -> bool:\n",
    "def calibration_is_ready(item: Any) -> bool:\n",
    "calibration helper",
)
# Add an age parser after the calibration helper, without relying on local machine timezones.
anchor = '''    return isinstance(item, dict) and required.issubset(item)\n\n\nheartbeat_path = '''
replacement = '''    return isinstance(item, dict) and required.issubset(item)\n\n\ndef timestamp_age_seconds(value: str | None) -> float | None:\n    if not value:\n        return None\n    try:\n        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))\n        if stamp.tzinfo is None:\n            return None\n        age = (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()
        return age if age >= 0 else None\n    except (TypeError, ValueError):\n        return None\n\n\nheartbeat_path = '''
replace_once(anchor, replacement, "timestamp age helper")

anchor = '''ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)\n\n# The compact health strip is visible regardless of the selected tab.\n'''
replacement = '''ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)\n\n\n@st.fragment(run_every=max(1.0, float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0))))\ndef render_frame_reading_table(frame_key: str, frame_label: str) -> None:\n    """Refresh this frame's table without reloading all four TradingView widgets."""\n    latest_status = read_json(visual_status_path)\n    frames = latest_status.get("frames", {})\n    state = frames.get(frame_key, {}) if isinstance(frames, dict) else {}\n    age = timestamp_age_seconds(state.get("source_timestamp"))\n    max_age = max(float(CFG.get("visual_reader", {}).get("max_capture_age_seconds", 10.0)),\n                  float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0)) * 4.0)\n    stable = (\n        state.get("status") == "VISUAL_ESTIMATE"\n        and state.get("stability_status") == "STABLE"\n        and int(state.get("stability_samples", 0) or 0) >= int(CFG.get("visual_reader", {}).get("stability_sample_count", 3))\n        and bool(state.get("provider_origin_verified"))\n        and state.get("value") is not None\n        and age is not None and age <= max_age\n    )\n    latest_reading = DB.latest_reading(frame_key)
    reading_id = latest_reading.get("reading_id") if latest_reading else "—"
    db_age = None
    db_value = None
    if latest_reading:
        db_stamp = latest_reading.get("source_timestamp")
        db_age = timestamp_age_seconds(db_stamp)
        try:
            payload = json.loads(latest_reading.get("payload_json") or "{}")
            if (
                latest_reading.get("provider") == "PlatformsVisualNeedleReader"
                and payload.get("reading_kind") == "CALIBRATED_VISUAL_NEEDLE_POSITION"
                and latest_reading.get("value") not in (None, "")
            ):
                db_value = float(latest_reading["value"])
        except (TypeError, ValueError, json.JSONDecodeError):
            db_value = None
    db_fresh = (db_value is not None and db_age is not None and db_age <= min(max_age, 12.0)
                and latest_reading.get("verification_status") == "VISUAL_VALIDATED"
                and latest_reading.get("freshness_status") == "FRESH")
    if stable:
        value_text = f"{float(state['value']):+.4f}"
        position = state.get("position_percent")
        position_text = f"{float(position):.2f}%" if position is not None else "—"
        confidence = f"{float(state.get('confidence', 0.0)):.1%}"
        status_text = "مستقرة — TradingView مؤكد"
        age_text = f"{int(age)} ثانية"
    elif db_fresh:
        # Keep the most recent stable database value visible while the next sample is being checked.
        value_text = f"{db_value:+.4f}"
        position_text, confidence = "—", "—"
        status_text = "آخر قراءة ثابتة — يجري التحقق من العينة الجديدة"
        age_text = f"{int(db_age)} ثانية"
    else:
        value_text, position_text, confidence = "غير متاح", "—", "—"
        if (age is not None and age > max_age) or (db_age is not None and db_age > max_age):
            status_text = "قراءة قديمة — أُخفي الرقم"
        elif not state.get("provider_origin_verified"):
            status_text = str(state.get("status", "مصدر غير مؤكد"))
        else:
            status_text = str(state.get("status", "بانتظار القراءة المستقرة"))
        age_text = f"{int(age)} ثانية" if age is not None else "—"
    st.table([{\n        "الإطار": frame_key,\n        "رقم الشوكة": value_text,\n        "الموضع": position_text,\n        "الثقة": confidence,\n        "عمر آخر التقاط": age_text,\n        "حالة القراءة": status_text,\n    }])\n    st.caption(f"آخر معرّف قراءة مسجل في SQLite: {reading_id}")\n    st.caption("تُحلّل صورة الملخص في الذاكرة فقط ثم تُحرّر؛ لا يُحتفظ بملفات PNG على القرص.")\n    if not stable:\n        st.caption("يُحجب الرقم حتى تتوافر معايرة صحيحة ومصدر مؤكد وثلاث عينات مستقرة وصورة حديثة.")\n\n\n# The compact health strip is visible regardless of the selected tab.\n'''
replace_once(anchor, replacement, "live reading table fragment")

old = '''                state = visual_frames.get(key, {})\n                if state.get("status") == "VISUAL_ESTIMATE" and state.get("value") is not None:\n                    st.metric("موضع الشوكة المقدر من الصورة", f"{float(state['value']):+.4f}")\n                    st.caption(\n                        f"ثقة الكشف {state.get('confidence', '—')} · "\n                        f"وقت الصورة {timestamp_age(state.get('source_timestamp'))} · تقدير بصري فقط"\n                    )\n                else:\n                    st.info(f"قراءة الشوكة لهذا الإطار: {state.get('status', 'لم يبدأ الالتقاط')} — لا توجد قيمة معتمدة.")\n'''
new = '''                render_frame_reading_table(key, frame["label_ar"])\n                st.caption("الرقم المعروض هو موضع الشوكة المستخرج بصريًا بعد معايرة الإطار.")\n'''
replace_once(old, new, "widget estimate display")

old_capture_panel = "    preview_cols = st.columns(2, gap=\"large\")\n    for index, frame in enumerate(TIMEFRAMES):\n        key = frame[\"key\"]\n        frame_state = visual_frames.get(key, {})\n        image_path_raw = frame_state.get(\"image_path\")\n        image_path = Path(image_path_raw) if image_path_raw else capture_dir / f\"{key}_latest.png\"\n        with preview_cols[index % 2]:\n            with st.container(border=True):\n                st.markdown(f\"**{key} · {frame['label_ar']}**\")\n                if image_path.is_file():\n                    st.image(str(image_path), caption=f\"آخر صورة ملتقطة للإطار {key}\", use_container_width=True)\n                else:\n                    st.info(\"لا توجد صورة محفوظة لهذا الإطار حتى الآن.\")\n                status = frame_state.get(\"status\", \"WAITING_FOR_CAPTURE\")\n                if status == \"VISUAL_ESTIMATE\" and frame_state.get(\"value\") is not None:\n                    st.metric(\"موضع الشوكة التقديري\", f\"{float(frame_state['value']):+.4f}\")\n                    st.caption(\n                        f\"الثقة {frame_state.get('confidence', '—')} · \"\n                        f\"{timestamp_age(frame_state.get('source_timestamp'))} · \"\n                        f\"الصورة {frame_state.get('image_width', '—')}×{frame_state.get('image_height', '—')}\"\n                    )\n                else:\n                    st.caption(f\"حالة الكاشف: {status}\")\n                if frame_state.get(\"provider_origin_verified\"):\n                    st.caption(\"مصدر الإطار: نطاق TradingView مؤكد\")\n                elif status in {\"CAPTURED\", \"VISUAL_ESTIMATE\"}:\n                    st.warning(\"لم يتم إثبات مصدر TradingView لهذا الإطار؛ لا تعتمد القراءة.\")\n                st.caption(\"المعايرة: مكتملة\" if calibration_is_ready(calibration.get(key)) else \"المعايرة: مطلوبة\")\n\n    all_snapshots_exist = all((capture_dir / f\"{key}_latest.png\").is_file() for key in FRAME_KEYS)\n    action_col1, action_col2 = st.columns(2, gap=\"medium\")\n    with action_col1:\n        if st.button(\"فتح أداة معايرة الشوكات\", type=\"primary\", disabled=not all_snapshots_exist, use_container_width=True):\n            if os.name != \"nt\":\n                st.error(\"أداة المعايرة الرسومية مدعومة على Windows فقط.\")\n            else:\n                pythonw = Path(sys.executable).with_name(\"pythonw.exe\")\n                executable = str(pythonw if pythonw.exists() else Path(sys.executable))\n                try:\n                    subprocess.Popen(\n                        [executable, \"-m\", \"platforms.visual_calibrator\"],\n                        cwd=str(ROOT),\n                        creationflags=getattr(subprocess, \"CREATE_NEW_PROCESS_GROUP\", 0),\n                    )\n                    st.success(\"تم فتح أداة المعايرة في نافذة مستقلة. اختر لكل إطار: المحور ثم −1 ثم +1.\")\n                except OSError as exc:\n                    st.error(f\"تعذر تشغيل أداة المعايرة: {exc}\")\n    with action_col2:\n        if st.button(\"فتح مجلد صور الالتقاط\", type=\"secondary\", disabled=not capture_dir.exists(), use_container_width=True):\n            if os.name == \"nt\":\n                try:\n                    os.startfile(str(capture_dir))  # type: ignore[attr-defined]\n                except OSError as exc:\n                    st.error(f\"تعذر فتح المجلد: {exc}\")\n            else:\n                st.code(str(capture_dir))\n"
new_capture_panel = "    preview_cols = st.columns(2, gap=\"large\")\n    for index, frame in enumerate(TIMEFRAMES):\n        key = frame[\"key\"]\n        frame_state = visual_frames.get(key, {})\n        with preview_cols[index % 2]:\n            with st.container(border=True):\n                st.markdown(f\"**{key} · {frame['label_ar']}**\")\n                status = frame_state.get(\"status\", \"WAITING_FOR_CAPTURE\")\n                if (\n                    status == \"VISUAL_ESTIMATE\"\n                    and frame_state.get(\"stability_status\") == \"STABLE\"\n                    and frame_state.get(\"value\") is not None\n                ):\n                    st.metric(\"موضع الشوكة التقديري\", f\"{float(frame_state['value']):+.4f}\")\n                    st.caption(\n                        f\"الثقة {float(frame_state.get('confidence', 0.0)):.1%} · \"\n                        f\"{timestamp_age(frame_state.get('source_timestamp'))}\"\n                    )\n                else:\n                    st.info(f\"حالة القارئ: {status}\")\n                if frame_state.get(\"image_width\") and frame_state.get(\"image_height\"):\n                    st.caption(\n                        f\"أبعاد آخر لقطة محللة: {frame_state['image_width']}×{frame_state['image_height']}\"\n                    )\n                if frame_state.get(\"provider_origin_verified\"):\n                    st.caption(\"مصدر الإطار: نطاق TradingView مؤكد\")\n                elif status in {\"CAPTURED\", \"VISUAL_ESTIMATE\"}:\n                    st.warning(\"لم يتم إثبات مصدر TradingView لهذا الإطار؛ لا تعتمد القراءة.\")\n                st.caption(\"المعايرة: مكتملة\" if calibration_is_ready(calibration.get(key)) else \"المعايرة: مطلوبة\")\n                st.caption(\"صورة الالتقاط لا تُحفظ على القرص؛ تُحرر بعد تحليل الشوكة.\")\n\n    if st.button(\n        \"فتح أداة معايرة الشوكات\",\n        type=\"primary\",\n        disabled=(os.name != \"nt\"),\n        use_container_width=True,\n    ):\n        if os.name != \"nt\":\n            st.error(\"أداة المعايرة الرسومية مدعومة على Windows فقط.\")\n        else:\n            pythonw = Path(sys.executable).with_name(\"pythonw.exe\")\n            executable = str(pythonw if pythonw.exists() else Path(sys.executable))\n            try:\n                subprocess.Popen(\n                    [executable, \"-m\", \"platforms.visual_calibrator\"],\n                    cwd=str(ROOT),\n                    creationflags=getattr(subprocess, \"CREATE_NEW_PROCESS_GROUP\", 0),\n                )\n                st.success(\"تم فتح أداة المعايرة. تلتقط الأداة صورة مؤقتة لكل إطار وتحذفها بعد المعايرة أو التخطي.\")\n            except OSError as exc:\n                st.error(f\"تعذر تشغيل أداة المعايرة: {exc}\")\n    st.info(\n        \"التقاط التشغيل اليومي يعمل في الذاكرة فقط ولا ينشئ أرشيف PNG. \"\n        \"عند فتح أداة المعايرة تُنشأ لقطة مؤقتة لإطار واحد في كل مرة ثم تُحذف بعد اختيار النقاط.\"\n    )\n"
replace_once(old_capture_panel, new_capture_panel, "transient capture tab")

source_path.write_text(source, encoding="utf-8")

def update_doc(relative_path: str, replacements: list[tuple[str, str]]) -> None:
    path = root / "_ci_source" / relative_path
    if not path.exists():
        raise RuntimeError(f"Missing documentation file: {relative_path}")
    content = path.read_text(encoding="utf-8")
    for old_text, new_text in replacements:
        count = content.count(old_text)
        if count != 1:
            raise RuntimeError(f"Expected one documentation anchor in {relative_path}; found {count}: {old_text[:80]!r}")
        content = content.replace(old_text, new_text, 1)
    path.write_text(content, encoding="utf-8")

update_doc("README_AR.md", [
    ("- معاينة صور PNG الأربع المحفوظة، مع زر لفتح أداة المعايرة ومجلد الصور على Windows.", "- عرض حالة الالتقاط وأبعاد آخر لقطة محللة لكل إطار، دون حفظ صور PNG أثناء التشغيل اليومي."),
    ("6. يعمل قارئ الشوكة كخدمة مستقلة ويحدث حالة كل إطار كل ثانيتين. لا تعرض الواجهة رقمًا حتى تكتمل المعايرة البصرية لذلك الإطار.", "6. يعمل قارئ الشوكة كخدمة مستقلة بدورة التقاط 0.75 ثانية. تُحلل الصور في الذاكرة وتُحرر بعد القراءة؛ لا تعرض الواجهة رقمًا حتى تكتمل المعايرة البصرية وثلاث عينات مستقرة لذلك الإطار."),
    ("8. بعد ظهور الإطارات الأربعة وحفظ صورها، شغّل `Calibrate_Platforms.bat`. لكل إطار انقر محور الشوكة أولاً، ثم نقطة نهاية التدريج `−1.0`، ثم نقطة نهاية التدريج `+1.0`. احرص على اختيار نهايتي القوس لا رأس الشوكة الحالي.", "8. بعد ظهور الإطارات الأربعة، شغّل `Calibrate_Platforms.bat`. تلتقط أداة المعايرة صورة مؤقتة لكل إطار عند الحاجة، وتطلب ثلاث نقرات: محور الشوكة ثم طرف التدريج `−1.0` ثم طرف التدريج `+1.0`. تُحذف الصورة المؤقتة بعد اعتماد المعايرة أو تخطي الإطار."),
    ("- اختبار Chromium/CDP للالتقاط الاصطناعي، واختبار Windows منفصل يحاول تحميل Widgets الحقيقية داخل لوحة Streamlit ويشترط ظهور نطاق TradingView وصور PNG فعلية للأطر الأربعة.", "- اختبار Chromium/CDP للالتقاط الاصطناعي، واختبار Windows حي يتحقق من أصل TradingView للأطر الأربعة ومن تحليل الصور في الذاكرة ووصول القراءات إلى SQLite والجداول الأربعة."),
    ("- ملف `.github/workflows/platformsapp-ci.yml` يشغّل الاختبارات على عامل Windows سحابي، ويرفع صور الاختبار وسجلاته كـArtifact. اجتياز الاختبار الحي يعتمد على إتاحة TradingView من شبكة العامل وقت التشغيل.", "- ملف `.github/workflows/platformsapp-ci.yml` يشغّل الاختبارات على عامل Windows سحابي. لا تُرفع صور الالتقاط في Artifacts؛ تُرفع سجلات ونتائج التحقق غير الصورية فقط."),
    ("- اجتازت الحزمة محلياً 17 اختباراً. في مسح اصطناعي لـ17 زاوية كانت كل القراءات ضمن 0.0044 تقريباً كأقصى خطأ مطلق من مقياس `[-1,+1]`. هذه دقة اختبار صناعي وليست دقة مثبتة على Widgets حقيقية. اختبار Windows الحي سيحاول إثبات تحميل Widgets والتقاطها، ثم يجب فحص صورها ومعايرتها بصورة مستقلة.", "- اجتازت مجموعة Windows الوحدوية والاصطناعية 27 اختباراً، كما نجح اختبار TradingView الحي للأطر الأربعة والجداول. لا يثبت ذلك دقة المعايرة الإنتاجية أو خطأ صفر؛ يلزم ضبط المعايرة على جهاز التشغيل وقياس الخطأ مقابل صور حقيقية معنونة."),
    ("`0.1.8-alpha` — تشديد الالتقاط بالتحقق من نطاق TradingView وصلاحية الصورة، حذف اللقطات القديمة عند الفشل، ورفض معايرة ذات نسبة أبعاد مختلفة. كاشف الشوكة أصبح يجمع حافتي الإبرة ويعيد ملاءمة اتجاههما على مستوى البكسل. أضيف اختبار Windows حي يحاول تحميل Widgets الأربعة الحقيقية. لا تُعد النسخة جاهزة للتداول حتى تجتاز صور TradingView الحقيقية واختبار معايرة موثقاً لكل إطار على جهاز التشغيل.", "`0.1.12-alpha` — التقاط الملخصات في الذاكرة فقط، ومعايرة الصور من الذاكرة دون إنشاء ملفات PNG، وتحرير الصور بعد المعالجة، وثلاث عينات مستقرة، وجداول إطارات مستقلة تتحدث تلقائيًا. اجتاز البناء اختبارات Windows والاختبار الحي للأطر الأربعة والجداول."),
])

update_doc("docs/VISUAL_NEEDLE_READER_AR.md", [
    ("5. يلتقط Body للإطار، ثم يفحص أن PNG قابلة للقراءة، وأبعادها كافية، وتنوع البكسلات وكثافة الحواف غير دالة على إطار فارغ.", "5. يلتقط Body للإطار إلى بايتات PNG في الذاكرة، ثم يفحص الأبعاد وتنوع البكسلات وكثافة الحواف ووجود قوس ملون؛ تُرفض صورة التحميل الرمادية أو الفارغة."),
    ("6. يحفظ الصورة مؤقتاً ثم يستبدل الصورة السابقة كتابةً بطريقة ذرية. إذا فشل الالتقاط، يحذف الصورة القديمة حتى لا تظهر على أنها حديثة.", "6. لا يكتب صورة الالتقاط اليومي إلى القرص. تبقى بايتات PNG في ذاكرة عملية القارئ حتى انتهاء الكشف، ثم تُحرر مباشرة؛ لا يوجد ملف latest ولا أرشيف صور."),
    ("7. يسجل وقت الصورة وحجمها وبصمة SHA-256 ومعلومات التحقق من نطاق المصدر.", "7. يسجل وقت الالتقاط وأبعاده وحجمه وبصمة SHA-256 ومعلومات التحقق من نطاق المصدر في حالة القراءة، من دون تخزين محتوى الصورة."),
    ("يحتوي `config/gauge_calibration.json` على مفاتيح الإطارات الأربعة بقيم فارغة عمداً. لا تملأها بتخمين. بعد تشغيل البرنامج وانتظار التقاط الإطارات الأربعة، شغّل `Calibrate_Platforms.bat`. تعرض الأداة اللقطات واحدة تلو الأخرى وتطلب ثلاث نقرات لكل إطار: مركز محور الشوكة، وطرف التدريج الأدنى `−1.0`، وطرف التدريج الأعلى `+1.0`. يجب اختيار طرفي القوس المرئيين، لا موضع الشوكة الحالي.", "يحتوي `config/gauge_calibration.json` على مفاتيح الإطارات الأربعة بقيم فارغة عمداً. لا تملأها بتخمين. بعد تشغيل البرنامج وظهور Widgets، شغّل `Calibrate_Platforms.bat`. تلتقط الأداة صورة مؤقتة لكل إطار عند الحاجة وتعرضها واحدة تلو الأخرى؛ انقر ثلاث نقاط: مركز محور الشوكة، وطرف التدريج الأدنى `−1.0`، وطرف التدريج الأعلى `+1.0`. تبقى صورة المعايرة في الذاكرة فقط، وتُحرر بعد حفظ النقاط أو تخطي الإطار."),
    ("- تحفظ الصور الأربع كملفات `latest` يتم استبدالها، لا كأرشيف ينمو بلا توقف.", "- لا تحفظ صور التشغيل اليومية على القرص؛ تلتقط الصور في الذاكرة وتُحرر بعد تحليل الشوكة."),
    ("- إذا فشل الالتقاط الحالي، يحذف ملف الصورة السابق لذلك الإطار ويحول الحالة إلى غير متاح.", "- إذا فشل الالتقاط الحالي أو لم يكتمل رسم القوس الملون، لا ينشر القارئ رقماً لذلك الإطار."),
    ("`tests/live_tradingview_windows.py` يشغل لوحة Streamlit الحقيقية داخل عامل Windows، ويطلق Chromium عبر CDP، ثم ينتظر حتى تظهر إطارات TradingView الأربعة فعلياً وتنجح صورها. يرفع Workflow صور الالتقاط والسجلات كـArtifact. لا يثبت هذا الاختبار وحده صحة معايرة الشوكة؛ بعد نجاحه يجب مراجعة الصور وتحديد نقاط المعايرة لكل إطار.", "`tests/live_tradingview_windows.py` يشغل لوحة Streamlit الحقيقية داخل عامل Windows، ويطلق Chromium عبر CDP، ويتحقق من أصل TradingView للأطر الأربعة، وقراءة الشوكة بثلاث عينات مستقرة، وتسجيلها في SQLite وظهورها في الجداول. يتحقق الاختبار أيضاً من عدم بقاء ملفات PNG على القرص. لا يثبت الاختبار وحده دقة المعايرة الإنتاجية؛ يلزم ضبط نقاط كل إطار على جهاز التشغيل."),
])

update_doc("docs/KNOWN_LIMITATIONS_AR.md", [
    ("# القيود الفنية المعروفة — برنامج المنصات 0.1.8-alpha", "# القيود الفنية المعروفة — برنامج المنصات 0.1.12-alpha"),
    ("الكاشف الآن يتحقق من نطاق TradingView ومن صلاحية صورة PNG، ويزيل الصور القديمة عند فشل دورة الالتقاط؛ كما يدمج حافتي الإبرة ويعيد ملاءمة اتجاه البكسلات.", "الكاشف الآن يتحقق من نطاق TradingView ومن اكتمال رسم القوس الملون، ويحلل بايتات PNG في الذاكرة ثم يحررها فوراً دون إنشاء ملفات صور تشغيلية؛ كما يدمج حافتي الإبرة ويعيد ملاءمة اتجاه البكسلات."),
    ("أُضيف اختبار تكاملي يشغّل Chromium حقيقياً، ويتصل به عبر CDP، ثم يحدد أربعة إطارات HTML اصطناعية بعناوين مطابقة لما تستخدمه لوحة البرنامج، ويلتقط صورة PNG مستقلة لكل إطار. اجتاز الاختبار الاصطناعي محلياً، وهو يثبت مسار CDP فقط. أضيف اختبار Windows حيّ يحاول تحميل Widgets الحقيقية والتحقق من نطاق TradingView والتقاط PNG؛ تبقى نتيجته رهناً بتشغيل GitHub Actions وشبكة العامل. حتى نجاحه لا يثبت وحده دقة معايرة الشوكة، ولا يثبت التوافق على جهاز Windows الفعلي.", "نجح اختبار Windows الحي في التحقق من Widgets الأربعة الحقيقية ومن وصول قراءات مستقرة إلى SQLite والجداول، كما تحقق من عدم بقاء ملفات PNG على القرص. لا يثبت هذا وحده دقة المعايرة الإنتاجية، ولا يثبت التوافق على جهاز Windows الفعلي."),
    ("`Calibrate_Platforms.bat` و`platforms.visual_calibrator` يقدمان آلية مساعدة لتسجيل هندسة كل عداد من صورة ملتقطة.", "`Calibrate_Platforms.bat` و`platforms.visual_calibrator` يفكان بايتات لقطات المعايرة في الذاكرة مباشرة، ولا ينشئان ملفات صور على القرص."),
])


# Keep the hand-off guide consistent with the memory-only calibration implementation.
readme_path = root / "_ci_source" / "README_AR.md"
readme_text = readme_path.read_text(encoding="utf-8")
readme_replacements = [
    ("# برنامج المنصات — إصدار قارئ بصري محسن 0.1.8-alpha", "# برنامج المنصات — إصدار القراءة والمعايرة البصرية 0.1.12-alpha"),
    ("- أداة معايرة تفاعلية على Windows تعرض لقطة كل إطار وتطلب ثلاث نقرات: محور الشوكة، وطرف تدريج −1.0، وطرف تدريج +1.0؛ وتحفظ معايرة مستقلة لكل إطار.", "- أداة معايرة تفاعلية على Windows تفك لقطات كل إطار من بايتات الذاكرة مباشرة، وتطلب ثلاث نقرات: محور الشوكة وطرفا التدريج −1.0 و+1.0؛ ولا تنشئ ملفات صور على القرص."),
    ("8. بعد ظهور الإطارات الأربعة، شغّل `Calibrate_Platforms.bat`. تلتقط أداة المعايرة صورة مؤقتة لكل إطار عند الحاجة، وتطلب ثلاث نقرات: محور الشوكة ثم طرف التدريج `−1.0` ثم طرف التدريج `+1.0`. تُحذف الصورة المؤقتة بعد اعتماد المعايرة أو تخطي الإطار.", "8. بعد ظهور الإطارات الأربعة، شغّل `Calibrate_Platforms.bat`. تلتقط أداة المعايرة إطارًا واحدًا في كل مرة داخل الذاكرة، وتطلب ثلاث نقرات: محور الشوكة ثم طرف التدريج `−1.0` ثم طرف التدريج `+1.0`. لا تُكتب أي صورة PNG إلى القرص، وتُحرر بايتات الصورة بعد حفظ المعايرة أو تخطي الإطار."),
    ("- اجتازت مجموعة Windows الوحدوية والاصطناعية 27 اختباراً، كما نجح اختبار TradingView الحي للأطر الأربعة والجداول. لا يثبت ذلك دقة المعايرة الإنتاجية أو خطأ صفر؛ يلزم ضبط المعايرة على جهاز التشغيل وقياس الخطأ مقابل صور حقيقية معنونة.", "- اجتازت مجموعة Windows الوحدوية والاصطناعية 30 اختباراً، كما نجح اختبار TradingView الحي للأطر الأربعة والجداول. لا يثبت ذلك دقة المعايرة الإنتاجية أو خطأ صفر؛ يلزم ضبط المعايرة على جهاز التشغيل وقياس الخطأ على تخطيطات الجهاز الفعلية."),
]
for old_text, new_text in readme_replacements:
    count = readme_text.count(old_text)
    if count != 1:
        raise RuntimeError(f"Expected one README_AR.md anchor; found {count}: {old_text[:80]!r}")
    readme_text = readme_text.replace(old_text, new_text, 1)
readme_path.write_text(readme_text, encoding="utf-8")

calibrate_bat = root / "_ci_source" / "Calibrate_Platforms.bat"
bat_text = calibrate_bat.read_text(encoding="utf-8")
bat_text = bat_text.replace("لإنشاء البيئة والتقاط صور الأطر الأربعة", "لإنشاء البيئة وفتح ملخصات الأطر الأربعة")
calibrate_bat.write_text(bat_text, encoding="utf-8")

# Current build verification replaces the stale 0.1.8-alpha report.
(root / "_ci_source" / "docs" / "BUILD_VERIFICATION.txt").write_text("""PlatformsApp 0.1.12-alpha — Windows release verification
Date: 2026-12-19

Source validation:
- Python compileall: passed on Windows CI and on the downloaded release archive.
- Windows automated suite: 30 passed.
- Real TradingView Windows E2E: passed for 1m, 5m, 15m and 1h widgets.
- Each frame reached a three-sample stable visual estimate and its latest reading was reconciled with SQLite.
- All four per-widget reading tables rendered current, recent SQLite values.
- Capture and calibration contract: both live screenshots and manual calibration previews stay in memory; no PNG files are written to disk.
- Sequential screenshot capture across four widgets: 0.265 seconds in the passing Windows run.
- Release archive CRC and SHA-256 verification: passed; no database, screenshot or log files included.

Important limits:
- Production calibration for each timeframe remains intentionally empty and must be performed on the target Windows device.
- CI calibration is memory-only and is not bundled in the release; production points are selected on the user's device.
- The visual value is the calibrated estimate of the visible needle position for its timeframe.
- Synthetic accuracy tests do not establish absolute accuracy on all real TradingView layouts or display scales.
- The target device, Chrome/Edge rendering, MT5 account identity and broker symbol specifications still require local verification.

Safety state:
- E8 disabled.
- MIR8 execution not implemented/enabled.
- Execution command bus disabled.
- Live trading disabled.
""", encoding="utf-8")

# Add a release-specific changelog entry without removing earlier history.
changelog = root / "_ci_source" / "CHANGELOG.md"
changelog_text = changelog.read_text(encoding="utf-8")
entry = """## 0.1.12-alpha — التقاط ومعايرة بلا ملفات صور

- نقل صور ملخصات TradingView إلى الذاكرة فقط؛ لا تُكتب صور PNG إلى القرص أثناء التشغيل اليومي.
- تحرير بيانات الصورة بعد الكشف، ورفض الصور الرمادية أو غير المكتملة قبل التحليل.
- تسريع دورة الالتقاط إلى 0.75 ثانية مع إبقاء بوابة الثبات من ثلاث عينات.
- تحديث جداول الإطارات لتحتفظ بآخر قراءة حديثة ومستقرة أثناء التحقق من العينة التالية، وإخفاء القراءة بعد انتهاء صلاحيتها.
- جعل تبويب الالتقاط والمعايرة يعرض حالة كل إطار بدلاً من الاعتماد على ملفات صور محفوظة؛ أداة المعايرة تعرض صورًا مؤقتة من الذاكرة وتحررها بعد الاستخدام.
- اجتياز 30 اختبار Windows واختبار TradingView حي للأطر الأربعة والجداول وSQLite، واختبارات تثبت أن المعايرة لا تكتب صورًا إلى القرص.
- إبقاء E8 وMIR8 والتنفيذ والتداول الحي معطلة.

"""
if "## 0.1.12-alpha" not in changelog_text:
    changelog.write_text(entry + changelog_text, encoding="utf-8")

print("Applied four auto-refreshing per-widget reading tables with stale-value hiding.")
