"""Rules the model cannot talk its way past."""
import re

RISKY = re.compile(r"\b(delete|erase|remove|trash|send|pay|buy|purchase|order now|checkout|transfer|"
                   r"submit|post|publish|sign out|log out|uninstall|empty|reset)\b", re.I)
TERMINALS = {"Terminal", "iTerm2", "Warp", "Ghostty", "kitty", "Alacritty", "Script Editor"}
KEYS = {"enter", "tab", "escape", "space", "up", "down", "left", "right", "pageup", "pagedown",
        "cmd+l", "cmd+t", "cmd+f", "cmd+r", "cmd+n", "cmd+a", "cmd+c", "cmd+v", "cmd+z",
        "cmd+[", "cmd+]"}
SAFE_EARLY = {"open_app"}   # harmless enough to run at the shorter commit delay


def check(action: dict, label: str, front_app: str) -> str | None:
    """Return a reason to refuse, or None."""
    a = action["a"]
    if a in ("click", "click_xy") and RISKY.search(label or ""):
        return f"risky button: {label}"
    if a in ("type", "key") and front_app in TERMINALS:
        return f"will not type into {front_app}"
    if a == "key" and str(action.get("keys", "")).lower() not in KEYS:
        return f"key not allowed: {action.get('keys')}"
    if a == "open_url" and not str(action.get("url", "")).startswith(("https://", "http://")):
        return "only http(s) links"
    if a == "open_app" and action.get("app") in TERMINALS:
        return "will not open a terminal"
    return None
