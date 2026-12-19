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

source_path.write_text(source, encoding="utf-8")
print("Applied four auto-refreshing per-widget reading tables with stale-value hiding.")
