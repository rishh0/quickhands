"""Everything that touches macOS: pixels, accessibility tree, mouse and keyboard."""
import io
import subprocess
import time
from collections import deque

import ApplicationServices as AX
import numpy as np
import Quartz
from PIL import Image

from .config import Config
from .state import Element, Planned

ROLES = {"AXButton", "AXLink", "AXTextField", "AXTextArea", "AXSearchField", "AXCheckBox", "AXRadioButton",
         "AXPopUpButton", "AXComboBox", "AXMenuButton", "AXTab", "AXRow", "AXCell", "AXSlider", "AXHeading"}
ATTRS = ["AXRole", "AXTitle", "AXDescription", "AXValue", "AXPosition", "AXSize", "AXChildren", "AXPlaceholderValue"]
KEYCODES = {"enter": 36, "tab": 48, "space": 49, "escape": 53, "left": 123, "right": 124, "down": 125, "up": 126,
            "pageup": 116, "pagedown": 121, "a": 0, "c": 8, "f": 3, "l": 37, "n": 45, "r": 15, "t": 17, "v": 9,
            "z": 6, "[": 33, "]": 30}


def _text(v):
    return v.strip() if isinstance(v, str) else ""


def _pair(value, kind):
    if value is None:
        return None
    ok, out = AX.AXValueGetValue(value, kind, None)
    return out if ok else None


def _attrs(ref):
    err, values = AX.AXUIElementCopyMultipleAttributeValues(ref, ATTRS, 0, None)
    return None if err else dict(zip(ATTRS, values))


def _label(v):
    return next((t for t in map(_text, (v["AXTitle"], v["AXDescription"], v["AXPlaceholderValue"], v["AXValue"])) if t), "")


def _box(v):
    try:
        p, s = _pair(v["AXPosition"], AX.kAXValueCGPointType), _pair(v["AXSize"], AX.kAXValueCGSizeType)
    except (TypeError, ValueError):
        return None
    return (p.x, p.y, s.width, s.height) if p and s else None


class MacDesktop:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.display = Quartz.CGMainDisplayID()
        b = Quartz.CGDisplayBounds(self.display)
        self.w, self.h = b.size.width, b.size.height
        self.iw = cfg.image_width
        self.ih = round(self.iw * self.h / self.w)
        self.prev = None
        self.space = Quartz.CGColorSpaceCreateDeviceRGB()

    # -- pixels
    def grab(self):
        """Capture, scaled down. Returns (RGB array, did it change)."""
        shot = Quartz.CGDisplayCreateImage(self.display)
        if shot is None:
            raise RuntimeError("Screen capture failed: allow Screen Recording for your terminal, then restart it")
        buf = bytearray(self.iw * self.ih * 4)
        ctx = Quartz.CGBitmapContextCreate(buf, self.iw, self.ih, 8, self.iw * 4, self.space,
                                           Quartz.kCGImageAlphaNoneSkipLast)
        Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationLow)
        Quartz.CGContextDrawImage(ctx, ((0, 0), (self.iw, self.ih)), shot)
        rgb = np.frombuffer(buf, np.uint8).reshape(self.ih, self.iw, 4)[:, :, :3]
        # 32px tiles; the menu bar is skipped so the clock does not count as a change
        grey = rgb[32:, :, 1][::2, ::2].astype(np.float32)
        gh, gw = grey.shape[0] // 16 * 16, grey.shape[1] // 16 * 16
        tiles = grey[:gh, :gw].reshape(gh // 16, 16, gw // 16, 16)
        changed = self.prev is None or float(
            np.abs(tiles - self.prev).mean(axis=(1, 3)).max()) > self.cfg.change_threshold
        if changed:
            self.prev = tiles
        return rgb, changed

    def encode(self, rgb) -> bytes:
        out = io.BytesIO()
        Image.fromarray(rgb).save(out, "JPEG", quality=60)
        return out.getvalue()

    # -- accessibility
    def _front(self):
        # NSWorkspace needs a run loop to stay current; the window list does not.
        for w in Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0) or []:
            if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowAlpha", 1) > 0:
                return w["kCGWindowOwnerPID"], w.get("kCGWindowOwnerName", "")
        return None, ""

    def front_app(self) -> str:
        return self._front()[1]

    def elements(self, limit=70, budget=0.4) -> list[Element]:
        pid, _ = self._front()
        if pid is None:
            return []
        app = AX.AXUIElementCreateApplication(pid)
        AX.AXUIElementSetMessagingTimeout(app, 0.25)
        AX.AXUIElementSetAttributeValue(app, "AXManualAccessibility", True)   # Chromium apps need this
        err, window = AX.AXUIElementCopyAttributeValue(app, "AXFocusedWindow", None)
        todo, page, chrome = deque([(window if not err and window else app, False)]), [], []
        end = time.time() + budget
        while todo and len(page) < limit and time.time() < end:
            ref, in_page = todo.popleft()
            v = _attrs(ref)
            if not v:
                continue
            role, box = _text(v["AXRole"]), _box(v)
            if role in ("AXMenuBar", "AXMenu"):
                continue
            visible = box and box[2] > 3 and box[3] > 3 and box[0] < self.w and box[1] < self.h \
                and box[0] + box[2] > 0 and box[1] + box[3] > 0
            label = _label(v)
            if role in ROLES and visible and (label or "Text" in role or role == "AXSearchField"):
                (page if in_page else chrome).append(Element(0, role[2:], label.replace("\n", " "), *box, ref))
            try:
                todo.extend((c, in_page or role == "AXWebArea") for c in v["AXChildren"] or [])
            except TypeError:
                pass
        # Web pages can be large: keep the page itself in reading order, then the window controls.
        page.sort(key=lambda e: (round(e.y / 12), e.x))
        found = (page + chrome)[:limit]
        for i, e in enumerate(found, 1):
            e.id = i
        return found

    def locate(self, plan: Planned):
        """Where is the target now? Returns (point, problem)."""
        action = plan.action
        if action["a"] == "click":
            v = _attrs(plan.target.ref)
            box = _box(v) if v else None
            if not box:
                return None, f"'{plan.target.label}' is gone"
            if _text(v["AXRole"])[2:] != plan.target.role or _label(v).replace("\n", " ") != plan.target.label:
                return None, f"'{plan.target.label}' is now '{_label(v)[:40]}'"
            x, y = box[0] + box[2] / 2, box[1] + box[3] / 2     # follows the element if it moved
            if not (0 <= x < self.w and 0 <= y < self.h):
                return None, f"'{plan.target.label}' is off screen"
            return (x, y), None
        if action["a"] == "click_xy":
            fx, fy = float(action["x"]) / 1000, float(action["y"]) / 1000
            if not (0 <= fx <= 1 and 0 <= fy <= 1):
                return None, "coordinates outside the screen"
            cx, cy = int(fx * self.iw), int(fy * self.ih)
            area = np.s_[max(0, cy - 20):cy + 20, max(0, cx - 40):cx + 40]
            fresh = self._quick()
            if np.abs(fresh[area].astype(int) - plan.frame.image[area].astype(int)).mean() > 12:
                return None, "the pixels there changed"
            return (fx * self.w, fy * self.h), None
        return None, None

    def _quick(self):
        prev = self.prev
        rgb, _ = self.grab()
        self.prev = prev       # do not hide this change from the observe loop
        return rgb

    # -- acting
    def perform(self, action: dict, where, cancelled) -> bool:
        a = action["a"]
        if a in ("open_app", "open_url"):
            target = ["-a", action["app"]] if a == "open_app" else [action["url"]]
            done = subprocess.run(["open", *target], capture_output=True, text=True, timeout=10)
            if done.returncode:
                raise RuntimeError(done.stderr.strip()[:120])
            return a == "open_url" or self._wait_front(action["app"], cancelled)
        if a in ("click", "click_xy"):
            for kind in (Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
                self._post(Quartz.CGEventCreateMouseEvent(None, kind, where, Quartz.kCGMouseButtonLeft))
                time.sleep(0.01)
            return True
        if a == "type":
            for ch in str(action["text"]):
                if cancelled():
                    return False      # stops mid-word if the user changes their mind
                for down in (True, False):
                    e = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                    Quartz.CGEventSetFlags(e, 0)
                    Quartz.CGEventKeyboardSetUnicodeString(e, len(ch.encode("utf-16-le")) // 2, ch)
                    self._post(e)
                time.sleep(0.006)
            if action.get("enter"):
                if cancelled():
                    return False
                self._key("enter")
            return True
        if a == "key":
            self._key(action["keys"].lower())
            return True
        if a == "scroll":
            step = 8 if action.get("dir") == "up" else -8
            for _ in range(5):
                self._post(Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 1, step))
                time.sleep(0.01)
            return True
        raise ValueError(f"unknown action {a}")

    def _post(self, event):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def _key(self, combo):
        *mods, key = combo.split("+")
        for down in (True, False):
            e = Quartz.CGEventCreateKeyboardEvent(None, KEYCODES[key], down)
            Quartz.CGEventSetFlags(e, Quartz.kCGEventFlagMaskCommand if "cmd" in mods else 0)
            self._post(e)
            time.sleep(0.01)

    def _wait_front(self, app, cancelled, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end and not cancelled():
            if self.front_app().lower() == app.lower():
                return True
            time.sleep(0.02)
        return not cancelled()
