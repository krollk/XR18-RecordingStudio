"""Take-local group layers, resolved identically for audition and final export."""
import copy
from .room_math import ICONS, number, validate_groups, validate_restore_gains
from .storage import StudioError

# Mix bases range from -60 to +12 dB; the group can span that full range.
MIX_GROUP_GAIN_MAX = 72.


def normalize(mix):
    return {**mix, "groups": mix.get("groups", []), "gains": mix.get("gains", {}), "icons": mix.get("icons", {})}


def groups_with_rest(mix):
    groups = mix.get("groups", [])
    used = {i for g in groups for i in g["members"]}
    rest = [c["input"] for c in mix["channels"] if c["input"] not in used]
    return groups + ([{"id": "ungrouped", "name": "Ungrouped", "icon": "auto", "members": rest}] if rest else [])


def validate_layers(mix, channels):
    inputs = {c["input"] for c in channels}
    groups = validate_groups(mix.get("groups", []), inputs=inputs)
    allowed = {g["id"] for g in groups_with_rest({"channels": channels, "groups": groups})}
    gains = mix.get("gains", {})
    if not isinstance(gains, dict) or set(gains) - allowed:
        raise StudioError("Invalid mix group gains", 400)
    gains = {k: number(v, -60, MIX_GROUP_GAIN_MAX) for k, v in gains.items()}
    remembered = validate_restore_gains(mix, allowed, MIX_GROUP_GAIN_MAX)
    # One limit for the entire group preserves the relative input balance.
    for g in groups_with_rest({"channels": channels, "groups": groups}):
        if gains.get(g["id"], 0) > -60:
            active = [c["gain_db"] for c in channels if c["input"] in g["members"] and not c.get("off", False)]
            if active:
                gains[g["id"]] = min(gains.get(g["id"], 0), 12 - max(active))
            if g["id"] in remembered:
                remembered[g["id"]] = gains.get(g["id"], 0)
    icons = mix.get("icons", {})
    if not isinstance(icons, dict) or any(k not in {str(i) for i in inputs} or v not in ICONS for k, v in icons.items()):
        raise StudioError("Invalid mix input pictures", 400)
    result = {"groups": groups, "gains": gains, "icons": dict(icons)}
    if "restore_gains" in mix:
        result["restore_gains"] = remembered
    return result


def audio_mix(mix):
    result = {"master_db": mix["master_db"], "channels": copy.deepcopy(mix["channels"])}
    off_inputs = {c["input"] for c in mix["channels"] if c.get("off", False)}
    # Off is a saved fader state, not the user's independent mute switch.
    # Remove UI-only fields before hashing or sending coefficients to the engine.
    for c in result["channels"]:
        if c.pop("off", False):
            c["mute"] = True
            c["gain_db"] = 0
    for group in groups_with_rest(mix):
        gain = mix.get("gains", {}).get(group["id"], 0)
        for c in result["channels"]:
            if c["input"] in group["members"]:
                if gain <= -60:
                    c["mute"] = True
                elif gain and c["input"] not in off_inputs:
                    c["gain_db"] += gain
    return result
