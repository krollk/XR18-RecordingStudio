"""Independent input/group gains, ported from XR Personal Mix (without More Me)."""
import copy
import math
import re
from .storage import StudioError

SILENCE, GROUP_OFF = -90., -60.
# A finite room base can be just above -90 dB and reach +10 dB.
ROOM_GROUP_GAIN_MAX = 100.
ICONS = ("auto", "vocals", "playback", "mixer", "drums", "kick", "snare", "rack_tom", "floor_tom", "hi_hat", "cymbal", "ride", "overhead", "percussion", "congas", "tambourine", "shaker", "cowbell", "guitar", "electric_guitar", "bass", "ukulele", "violin", "cello", "keys", "piano", "trumpet", "trombone", "saxophone", "flute", "clarinet", "toms", "cymbals", "strings", "winds")


def number(value, lo, hi):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise StudioError("Control value outside supported range", 400)
    return float(value)


def to_wire(db):
    if db <= SILENCE: return 0.
    if db >= -10: return min(1., (db+30)/40)
    if db >= -30: return (db+50)/80
    if db >= -60: return (db+70)/160
    return (db+90)/480


def from_wire(v):
    number(v, 0, 1)
    if v == 0: return SILENCE
    if v >= .5: return v*40-30
    if v >= .25: return v*80-50
    if v >= .0625: return v*160-70
    return v*480-90


def wire(db, aux):
    v = to_wire(db)
    return max(1, math.floor(v*160+.5))/160 if aux and v else v


def same(a, b):
    return len(a) == len(b) and all(abs(x-y) <= .0015 and (x == 0) == (y == 0) for x,y in zip(a,b))


def groups_with_rest(groups):
    used = {i for g in groups for i in g["members"]}
    rest = sorted(set(range(1,18))-used)
    return groups + ([{"id":"ungrouped", "name":"Ungrouped", "members":rest, "icon":"auto"}] if rest else [])


def validate_groups(groups, pairs=(), inputs=range(1,18)):
    inputs = set(inputs)
    if not isinstance(groups, list) or len(groups)>len(inputs):
        raise StudioError(f"Use up to {len(inputs)} input groups", 400)
    result, ids, used = [], set(), set()
    for g in groups:
        if not isinstance(g,dict): raise StudioError("Invalid input group",400)
        key, name, members = g.get("id"), g.get("name"), g.get("members")
        if not isinstance(key,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",key) or key == "ungrouped" or key in ids:
            raise StudioError("Invalid group identifier",400)
        if not isinstance(name,str) or not 1<=len(name.strip())<=80:
            raise StudioError("Give the group a name",400)
        if not isinstance(members,list) or not members or any(type(i) is not int or i not in inputs for i in members) or len(set(members))!=len(members) or used.intersection(members):
            raise StudioError("Each input can belong to only one group",400)
        if g.get("icon","auto") not in ICONS: raise StudioError("Unknown instrument picture",400)
        ids.add(key); used.update(members)
        result.append({"id":key,"name":name.strip(),"members":sorted(members),"icon":g.get("icon","auto")})
    for a,b in pairs:
        if any((a in g["members"]) != (b in g["members"]) for g in result):
            raise StudioError(f"Linked inputs {a}/{b} must stay in the same group",400)
    return result


def effective(value):
    gains = {i:value["gains"].get(g["id"],0) for g in groups_with_rest(value["groups"]) for i in g["members"]}
    return [SILENCE if base<=SILENCE or gains.get(i,0)<=GROUP_OFF else base+gains.get(i,0)
            for i,base in enumerate(value["bases"],1)]


def group_gain(value, key, requested):
    group = next((g for g in groups_with_rest(value["groups"]) if g["id"]==key), None)
    if group is None: raise StudioError("Group no longer exists",409)
    requested=number(requested,GROUP_OFF,ROOM_GROUP_GAIN_MAX)
    if requested>GROUP_OFF:
        active=[value["bases"][i-1] for i in group["members"] if value["bases"][i-1]>SILENCE]
        if active: requested=max(max(-59.999,-89.999-min(active)),min(requested,10-max(active)))
    remembered = value.setdefault("restore_gains", {})
    previous = value["gains"].get(key, 0)
    if requested > GROUP_OFF:
        remembered[key] = requested
    elif previous > GROUP_OFF:
        remembered[key] = previous
    value["gains"][key]=requested


def validate_restore_gains(value, allowed, maximum=ROOM_GROUP_GAIN_MAX):
    remembered = value.get("restore_gains", {})
    if not isinstance(remembered, dict) or set(remembered) - set(allowed):
        raise StudioError("Invalid remembered group gains", 400)
    return {k: number(v, -59.999, maximum) for k, v in remembered.items()}


def edit(value, kind, target, requested, pairs=()):
    result=copy.deepcopy(value)
    if kind=="group": group_gain(result,target,requested)
    elif kind=="input":
        if type(target) is not int or target not in range(1,18): raise StudioError("Invalid input",400)
        requested=number(requested,SILENCE,10)
        members=next((list(p) for p in pairs if target in p),[target])
        gain=next((result["gains"].get(g["id"],0) for g in groups_with_rest(result["groups"]) if target in g["members"]),0)
        if requested>SILENCE and gain>GROUP_OFF: requested=max(-89.999-gain,min(requested,10-gain,10))
        for i in members: result["bases"][i-1]=requested
    else: raise StudioError("Unknown room control",400)
    return result


def regroup(value, groups, pairs=()):
    result=copy.deepcopy(value)
    result["groups"]=validate_groups(groups,pairs)
    keys={g["id"] for g in groups_with_rest(result["groups"])}
    result["gains"]={k:v for k,v in result["gains"].items() if k in keys}
    if "restore_gains" in result:
        result["restore_gains"]={k:v for k,v in result["restore_gains"].items() if k in keys}
    for key,gain in list(result["gains"].items()): group_gain(result,key,gain)
    return result


def validate_controls(value, pairs=()):
    if not isinstance(value,dict): raise StudioError("Invalid room mix",400)
    result=copy.deepcopy(value)
    if not isinstance(result.get("bases"),list) or len(result["bases"])!=17: raise StudioError("A room mix needs 17 input strips",400)
    result["bases"]=[number(v,SILENCE,10) for v in result["bases"]]
    result["groups"]=validate_groups(result.get("groups"),pairs)
    allowed={g["id"] for g in groups_with_rest(result["groups"])}
    if not isinstance(result.get("gains"),dict) or set(result["gains"])-allowed: raise StudioError("Invalid group gains",400)
    result["gains"]={k:number(v,GROUP_OFF,ROOM_GROUP_GAIN_MAX) for k,v in result["gains"].items()}
    if "restore_gains" in result:
        result["restore_gains"]=validate_restore_gains(result, allowed)
    if any(not -90<=v<=10.0001 for v in effective(result)): raise StudioError("Group gain exceeds available headroom",400)
    for a,b in pairs:
        if abs(result["bases"][a-1]-result["bases"][b-1])>.1: raise StudioError("Linked input levels must match",400)
    icons=result.get("icons",{})
    if not isinstance(icons,dict) or any(str(i) not in {str(n) for n in range(1,18)} or v not in ICONS for i,v in icons.items()): raise StudioError("Invalid input pictures",400)
    result["icons"]=icons
    return result
