"""XR18 Aux EQ snapshots used by saved personal mixes."""

from .storage import StudioError

TYPES = ("LCut", "LShv", "PEQ", "VEQ", "HShv", "HCut")
MODES = ("PEQ", "GEQ", "TEQ")
GRAPHIC_BANDS = (
    "20", "25", "31.5", "40", "50", "63", "80", "100", "125", "160", "200",
    "250", "315", "400", "500", "630", "800", "1k", "1k25", "1k6", "2k",
    "2k5", "3k15", "4k", "5k", "6k3", "8k", "10k", "12k5", "16k", "20k",
)


def normalised(value):
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise StudioError("Output EQ values must be in the XR18's normalised 0–1 range", 400)
    return float(value)


def validate_output_eq(snapshot):
    if not isinstance(snapshot, dict):
        raise StudioError("Invalid output EQ snapshot", 400)
    bus, enabled, mode = (snapshot.get(key) for key in ("sourceBus", "enabled", "mode"))
    bands, graphic = snapshot.get("bands"), snapshot.get("graphic")
    if (type(bus) is not int or bus not in range(1, 7) or type(enabled) is not bool or mode not in MODES
            or not isinstance(bands, list) or len(bands) != 6
            or not isinstance(graphic, list) or len(graphic) != len(GRAPHIC_BANDS)):
        raise StudioError("Output EQ needs an XR18 Aux, mode, six parametric bands and 31 graphic bands", 400)
    for band in bands:
        if not isinstance(band, dict) or band.get("type") not in TYPES:
            raise StudioError("Invalid XR18 EQ filter type", 400)
    return {
        "sourceBus": bus, "enabled": enabled, "mode": mode,
        "bands": [{"type": band["type"], **{k: normalised(band.get(k)) for k in ("f", "g", "q")}}
                  for band in bands],
        "graphic": [normalised(value) for value in graphic],
    }


def output_eq_values(destination, snapshot):
    """Build an ordered set of writes using the verified destination bus."""
    bus = f"/bus/{int(destination)}"
    on = f"{bus}/eq/on"
    parametric = {}
    for index, band in enumerate(snapshot["bands"], 1):
        base = f"{bus}/eq/{index}"
        parametric[f"{base}/type"] = TYPES.index(band["type"])
        parametric.update({f"{base}/{key}": band[key] for key in ("f", "g", "q")})
    graphic = {f"{bus}/geq/{band}": gain for band, gain in zip(GRAPHIC_BANDS, snapshot["graphic"])}
    values = {} if snapshot["enabled"] else {on: 0}
    if snapshot["mode"] == "PEQ":
        values.update(graphic)
        values.update(parametric)
    else:
        values.update(parametric)
        values.update(graphic)
    values[f"{bus}/eq/mode"] = MODES.index(snapshot["mode"])
    values[on] = int(snapshot["enabled"])
    return values


async def read_output_eq(client, expected, guards=None):
    guards = guards or {}
    raw = await client.read([*expected, *guards, "/xinfo"])
    info = raw["/xinfo"]
    if len(info) < 3 or info[1] != client.device or not isinstance(info[2], str) or not info[2].startswith("XR18"):
        raise StudioError("The connected mixer changed. Read console again.", 409)
    if any(raw[path] != value for path, value in guards.items()):
        raise StudioError("Console links or routing changed. Read console again.", 409)
    values = {}
    for path, target in expected.items():
        args = raw[path]
        if len(args) != 1:
            raise StudioError("XR18 returned an invalid output EQ value", 409)
        value = args[0]
        if type(target) is int:
            limit = len(TYPES) if path.endswith("/type") else len(MODES) if path.endswith("/mode") else 2
            if type(value) is not int or value not in range(limit):
                raise StudioError("XR18 returned an unknown output EQ setting", 409)
        else:
            value = normalised(value)
        values[path] = value
    return values


def different_eq_values(actual, expected):
    return {path: target for path, target in expected.items() if abs(actual[path] - target) > 1e-6}
