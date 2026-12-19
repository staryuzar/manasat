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
replacement = '''    return isinstance(item, dict) and required.issubset(item)\n\n\ndef timestamp_age_seconds(value: str | None) -> float | None:\n    if not value:\n        return None\n    try:\n        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))\n        if stamp.tzinfo is None:\n            stamp = stamp.replace(tzinfo=timezone.utc)\n        return max(0.0, (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds())\n    except (TypeError, ValueError):\n        return None\n\n\nheartbeat_path = '''
replace_once(anchor, replacement, "timestamp age helper")

anchor = '''ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)\n\n# The compact health strip is visible regardless of the selected tab.\n'''
replacement = '''ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)\n\n\n@st.fragment(run_every=max(1.0, float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0))))\ndef render_frame_reading_table(frame_key: str, frame_label: str) -> None:\n    """Refresh this frame's table without reloading all four TradingView widgets."""\n    latest_status = read_json(visual_status_path)\n    frames = latest_status.get("frames", {})\n    state = frames.get(frame_key, {}) if isinstance(frames, dict) else {}\n    age = timestamp_age_seconds(state.get("source_timestamp"))\n    max_age = max(float(CFG.get("visual_reader", {}).get("max_capture_age_seconds", 10.0)),\n                  float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0)) * 4.0)\n    stable = (\n        state.get("status") == "VISUAL_ESTIMATE"\n        and state.get("stability_status") == "STABLE"\n        and int(state.get("stability_samples", 0) or 0) >= int(CFG.get("visual_reader", {}).get("stability_sample_count", 3))\n        and bool(state.get("provider_origin_verified"))\n        and state.get("value") is not None\n        and age is not None and age <= max_age\n    )\n    latest_reading = DB.latest_reading(frame_key)
    reading_id = latest_reading.get("reading_id") if latest_reading else "—"
    db_age = None
    db_value = None
    if latest_reading:
        db_stamp = latest_reading.get("source_timestamp") or latest_reading.get("processed_at")
        db_age = timestamp_age_seconds(db_stamp)
        try:
            payload = json.loads(latest_reading.get("payload_json") or "{}")
            if (
                latest_reading.get("provider") == "PlatformsVisualNeedleReader"
                and payload.get("reading_kind") == "VISUAL_ESTIMATE_NOT_OFFICIAL_TRADINGVIEW_VALUE"
                and latest_reading.get("value") not in (None, "")
            ):
                db_value = float(latest_reading["value"])
        except (TypeError, ValueError, json.JSONDecodeError):
            db_value = None
    db_fresh = db_value is not None and db_age is not None and db_age <= max_age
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
new = '''                render_frame_reading_table(key, frame["label_ar"])\n                st.caption("كل رقم هو تقدير بصري لموضع الشوكة وليس قيمة رقمية رسمية من TradingView.")\n'''
replace_once(old, new, "widget estimate display")

old_capture_panel = "    preview_cols = st.columns(2, gap=\"large\")\n    for index, frame in enumerate(TIMEFRAMES):\n        key = frame[\"key\"]\n        frame_state = visual_frames.get(key, {})\n        image_path_raw = frame_state.get(\"image_path\")\n        image_path = Path(image_path_raw) if image_path_raw else capture_dir / f\"{key}_latest.png\"\n        with preview_cols[index % 2]:\n            with st.container(border=True):\n                st.markdown(f\"**{key} · {frame['label_ar']}**\")\n                if image_path.is_file():\n                    st.image(str(image_path), caption=f\"آخر صورة ملتقطة للإطار {key}\", use_container_width=True)\n                else:\n                    st.info(\"لا توجد صورة محفوظة لهذا الإطار حتى الآن.\")\n                status = frame_state.get(\"status\", \"WAITING_FOR_CAPTURE\")\n                if status == \"VISUAL_ESTIMATE\" and frame_state.get(\"value\") is not None:\n                    st.metric(\"موضع الشوكة التقديري\", f\"{float(frame_state['value']):+.4f}\")\n                    st.caption(\n                        f\"الثقة {frame_state.get('confidence', '—')} · \"\n                        f\"{timestamp_age(frame_state.get('source_timestamp'))} · \"\n                        f\"الصورة {frame_state.get('image_width', '—')}×{frame_state.get('image_height', '—')}\"\n                    )\n                else:\n                    st.caption(f\"حالة الكاشف: {status}\")\n                if frame_state.get(\"provider_origin_verified\"):\n                    st.caption(\"مصدر الإطار: نطاق TradingView مؤكد\")\n                elif status in {\"CAPTURED\", \"VISUAL_ESTIMATE\"}:\n                    st.warning(\"لم يتم إثبات مصدر TradingView لهذا الإطار؛ لا تعتمد القراءة.\")\n                st.caption(\"المعايرة: مكتملة\" if calibration_is_ready(calibration.get(key)) else \"المعايرة: مطلوبة\")\n\n    all_snapshots_exist = all((capture_dir / f\"{key}_latest.png\").is_file() for key in FRAME_KEYS)\n    action_col1, action_col2 = st.columns(2, gap=\"medium\")\n    with action_col1:\n        if st.button(\"فتح أداة معايرة الشوكات\", type=\"primary\", disabled=not all_snapshots_exist, use_container_width=True):\n            if os.name != \"nt\":\n                st.error(\"أداة المعايرة الرسومية مدعومة على Windows فقط.\")\n            else:\n                pythonw = Path(sys.executable).with_name(\"pythonw.exe\")\n                executable = str(pythonw if pythonw.exists() else Path(sys.executable))\n                try:\n                    subprocess.Popen(\n                        [executable, \"-m\", \"platforms.visual_calibrator\"],\n                        cwd=str(ROOT),\n                        creationflags=getattr(subprocess, \"CREATE_NEW_PROCESS_GROUP\", 0),\n                    )\n                    st.success(\"تم فتح أداة المعايرة في نافذة مستقلة. اختر لكل إطار: المحور ثم −1 ثم +1.\")\n                except OSError as exc:\n                    st.error(f\"تعذر تشغيل أداة المعايرة: {exc}\")\n    with action_col2:\n        if st.button(\"فتح مجلد صور الالتقاط\", type=\"secondary\", disabled=not capture_dir.exists(), use_container_width=True):\n            if os.name == \"nt\":\n                try:\n                    os.startfile(str(capture_dir))  # type: ignore[attr-defined]\n                except OSError as exc:\n                    st.error(f\"تعذر فتح المجلد: {exc}\")\n            else:\n                st.code(str(capture_dir))\n"
new_capture_panel = "    preview_cols = st.columns(2, gap=\"large\")\n    for index, frame in enumerate(TIMEFRAMES):\n        key = frame[\"key\"]\n        frame_state = visual_frames.get(key, {})\n        with preview_cols[index % 2]:\n            with st.container(border=True):\n                st.markdown(f\"**{key} · {frame['label_ar']}**\")\n                status = frame_state.get(\"status\", \"WAITING_FOR_CAPTURE\")\n                if (\n                    status == \"VISUAL_ESTIMATE\"\n                    and frame_state.get(\"stability_status\") == \"STABLE\"\n                    and frame_state.get(\"value\") is not None\n                ):\n                    st.metric(\"موضع الشوكة التقديري\", f\"{float(frame_state['value']):+.4f}\")\n                    st.caption(\n                        f\"الثقة {float(frame_state.get('confidence', 0.0)):.1%} · \"\n                        f\"{timestamp_age(frame_state.get('source_timestamp'))}\"\n                    )\n                else:\n                    st.info(f\"حالة القارئ: {status}\")\n                if frame_state.get(\"image_width\") and frame_state.get(\"image_height\"):\n                    st.caption(\n                        f\"أبعاد آخر لقطة محللة: {frame_state['image_width']}×{frame_state['image_height']}\"\n                    )\n                if frame_state.get(\"provider_origin_verified\"):\n                    st.caption(\"مصدر الإطار: نطاق TradingView مؤكد\")\n                elif status in {\"CAPTURED\", \"VISUAL_ESTIMATE\"}:\n                    st.warning(\"لم يتم إثبات مصدر TradingView لهذا الإطار؛ لا تعتمد القراءة.\")\n                st.caption(\"المعايرة: مكتملة\" if calibration_is_ready(calibration.get(key)) else \"المعايرة: مطلوبة\")\n                st.caption(\"صورة الالتقاط لا تُحفظ على القرص؛ تُحرر بعد تحليل الشوكة.\")\n\n    if st.button(\n        \"فتح أداة معايرة الشوكات\",\n        type=\"primary\",\n        disabled=(os.name != \"nt\"),\n        use_container_width=True,\n    ):\n        if os.name != \"nt\":\n            st.error(\"أداة المعايرة الرسومية مدعومة على Windows فقط.\")\n        else:\n            pythonw = Path(sys.executable).with_name(\"pythonw.exe\")\n            executable = str(pythonw if pythonw.exists() else Path(sys.executable))\n            try:\n                subprocess.Popen(\n                    [executable, \"-m\", \"platforms.visual_calibrator\"],\n                    cwd=str(ROOT),\n                    creationflags=getattr(subprocess, \"CREATE_NEW_PROCESS_GROUP\", 0),\n                )\n                st.success(\"تم فتح أداة المعايرة. تلتقط الأداة صورة مؤقتة لكل إطار وتحذفها بعد المعايرة أو التخطي.\")\n            except OSError as exc:\n                st.error(f\"تعذر تشغيل أداة المعايرة: {exc}\")\n    st.info(\n        \"التقاط التشغيل اليومي يعمل في الذاكرة فقط ولا ينشئ أرشيف PNG. \"\n        \"عند فتح أداة المعايرة تُنشأ لقطة مؤقتة لإطار واحد في كل مرة ثم تُحذف بعد اختيار النقاط.\"\n    )\n"
replace_once(old_capture_panel, new_capture_panel, "transient capture tab")

source_path.write_text(source, encoding="utf-8")
print("Applied four auto-refreshing per-widget reading tables with stale-value hiding.")
