import math
import re
from uuid import uuid4
from datetime import date as calendar_date
from .edits import Document
from .storage import StudioError, component, generation_name


class Shows:
    def __init__(self, storage):
        self.storage = storage

    def document(self):
        self.storage.check()
        return Document(self.storage.root / ".shows.json", [], self.storage.safe)

    def read(self):
        result = self.document().read()
        result["shows"] = result.pop("value")
        return result

    @staticmethod
    def validate(values):
        if not isinstance(values, list) or len(values) > 100:
            raise StudioError("Use up to 100 shows", 400)
        result, identifiers = [], set()
        for show in values:
            if not isinstance(show, dict):
                raise StudioError("Invalid show", 400)
            key = show.get("id") or uuid4().hex
            if not re.fullmatch(r"[a-f0-9]{32}", key) or key in identifiers:
                raise StudioError("Invalid or duplicate show identifier", 400)
            identifiers.add(key)
            name = component(show.get("name"))
            date, notes = show.get("date", ""), show.get("notes", "")
            if not isinstance(date, str) or (date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)) or not isinstance(notes, str) or len(notes)>10000:
                raise StudioError("Invalid show date or notes", 400)
            if date:
                try:
                    calendar_date.fromisoformat(date)
                except ValueError as error:
                    raise StudioError("Enter a valid show date", 400) from error
            items, ids = [], set()
            if not isinstance(show.get("items"), list) or len(show["items"])>500:
                raise StudioError("Use up to 500 checklist items", 400)
            for item in show["items"]:
                if not isinstance(item, dict):
                    raise StudioError("Invalid checklist item", 400)
                ident = item.get("id") or uuid4().hex
                if not re.fullmatch(r"[a-f0-9]{32}", ident) or ident in ids:
                    raise StudioError("Invalid or duplicate checklist identifier", 400)
                ids.add(ident)
                title, note, status = item.get("name"), item.get("notes", ""), item.get("status", "pending")
                if not isinstance(title, str) or not 1<=len(title.strip())<=80 or not isinstance(note,str) or len(note)>2000 or status not in ("pending","checked","issue"):
                    raise StudioError("Invalid checklist name, note or status", 400)
                value = {"id": ident, "name": title.strip(), "notes": note, "status": status}
                target = item.get("target")
                if target is not None:
                    if not isinstance(target, dict):
                        raise StudioError("Invalid checklist recording", 400)
                    a,b = target.get("start"),target.get("end")
                    if any(type(n) not in (float,int) or not math.isfinite(n) for n in (a,b)) or not 0<=a<b or b-a<.05:
                        raise StudioError("Invalid checklist section range", 400)
                    value["target"] = {"session":component(target.get("session")),"take":component(target.get("take")),
                                       "generation":generation_name(target.get("generation")),"start":a,"end":b}
                items.append(value)
            result.append({"id":key,"name":name,"date":date,"notes":notes,"items":items})
        return result

    def save(self, values, revision, action="save"):
        self.storage.check()
        self.storage.root.mkdir(exist_ok=True)
        self.document().change(revision, self.validate(values) if action == "save" else None, action=action, label="Show checklist")
        return self.read()

    def renamed(self, session, take, result):
        view=self.read()
        changed=False
        for show in view["shows"]:
            for item in show["items"]:
                target=item.get("target")
                if target and target["session"]==session and (take is None or target["take"]==take):
                    target.update(session=result["session"],take=result.get("take",target["take"]))
                    changed=True
        if changed:
            self.save(view["shows"],view["revision"])
