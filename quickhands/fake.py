"""A desktop made of dictionaries, for tests that inject faults a real screen produces only sometimes."""
import time

from .state import Element


class FakeDesktop:
    def __init__(self, app="Finder", items=None):
        self.app, self.items = app, dict(items or {})     # label -> (x, y)
        self.done: list[tuple] = []
        self.typed = ""
        self.dirty = True
        self.before_act = None        # hook: runs after planning, before the final check
        self.char_delay = 0.01

    def change(self, **items):
        self.items.update(items)
        self.dirty = True

    def grab(self):
        changed, self.dirty = self.dirty, False
        return dict(self.items), changed

    def encode(self, image):
        return b"jpeg"

    def front_app(self):
        return self.app

    def elements(self):
        return [Element(i, "Button", label, x, y, 10, 10, label) for i, (label, (x, y)) in
                enumerate(self.items.items(), 1)]

    def locate(self, plan):
        if self.before_act:
            hook, self.before_act = self.before_act, None
            hook(self)
        if plan.action["a"] != "click":
            return None, None
        label = plan.target.ref
        if label not in self.items:
            return None, f"'{label}' is gone"
        x, y = self.items[label]
        return (x + 5, y + 5), None

    def perform(self, action, where, cancelled):
        if action["a"] == "open_app":
            self.app = action["app"]
        if action["a"] == "type":
            for ch in action["text"]:
                if cancelled():
                    return False
                self.typed += ch
                time.sleep(self.char_delay)
        self.done.append((action["a"], action.get("app") or action.get("url") or action.get("text") or where))
        self.dirty = True
        return True
