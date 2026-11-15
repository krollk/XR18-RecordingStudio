"""Scenario/scene metadata for one console destination. Never sends OSC writes."""
import copy
from uuid import uuid4
from .storage import StudioError, utcnow


ACTIONS = {"save-preset", "update-preset", "edit-preset", "duplicate-preset", "delete-preset",
           "create-scenario", "rename-scenario", "delete-scenario"}


def named(value, kind):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise StudioError(f"Give the {kind} a name (up to 80 characters)", 400)
    return value.strip()


def change_library(current, names, payload):
    value = copy.deepcopy(current)
    scenarios = value.setdefault("scenarios", [])
    presets = value.setdefault("presets", [])
    action = payload["action"]
    if action.endswith("scenario"):
        scenario = None if action == "create-scenario" else next((s for s in scenarios if s["id"] == payload.get("id")), None)
        if action != "create-scenario" and not scenario:
            raise StudioError("Scenario no longer exists", 404)
        if action == "delete-scenario":
            if any(p.get("scenario", "") == scenario["id"] for p in presets):
                raise StudioError("Move or delete this scenario’s scenes first", 409)
            scenarios.remove(scenario)
        else:
            name = named(payload.get("name"), "scenario")
            if name.casefold() == "unfiled" or any(s is not scenario and s["name"].casefold() == name.casefold() for s in scenarios):
                raise StudioError("A scenario already has that name", 400)
            if scenario:
                scenario["name"] = name
            else:
                if len(scenarios) >= 50:
                    raise StudioError("Remove an empty scenario before adding another")
                scenarios.append({"id": uuid4().hex, "name": name})
        return value

    preset = next((p for p in presets if p["id"] == payload.get("id")), None)
    if action != "save-preset" and not preset:
        raise StudioError("Scene no longer exists", 404)
    if action == "delete-preset":
        presets.remove(preset)
        return value
    if action in ("save-preset", "duplicate-preset", "edit-preset"):
        name = named(payload.get("name"), "scene")
        scenario = payload.get("scenario", "")
        if not isinstance(scenario, str) or (scenario and not any(s["id"] == scenario for s in scenarios)):
            raise StudioError("Choose an existing scenario", 400)
        if any(p["name"].casefold() == name.casefold() and p.get("scenario", "") == scenario
               and (action != "edit-preset" or p is not preset) for p in presets):
            raise StudioError("This scenario already has a scene with that name", 400)
        if action != "edit-preset":
            if len(presets) >= 50:
                raise StudioError("Remove a saved scene before adding another")
            preset = copy.deepcopy(preset) if preset else {}
            preset.update(id=uuid4().hex, created_at=utcnow())
            presets.append(preset)
        preset.update(name=name, scenario=scenario)
    if action in ("save-preset", "update-preset"):
        if action == "update-preset" and payload.get("confirmed") is not True:
            raise StudioError("Confirm replacing this scene with the current mix", 400)
        preset["controls"] = {k: copy.deepcopy(value[k]) for k in
                              ("bases", "groups", "gains", "icons", "restore_gains") if k in value}
        preset["names"] = copy.deepcopy(names)
    preset["updated_at"] = utcnow()
    return value
