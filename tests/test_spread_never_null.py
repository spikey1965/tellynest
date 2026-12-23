"""0.75.3: the Devices page crashed in the home screen app, because a helper used as ...helper() returned null there. A spread helper has to give a list."""
import os
import re

JS = open(os.path.join(os.path.dirname(__file__), "..", "app", "tellynest", "static", "app.js"), encoding="utf-8").read()


def offenders(js):
    out = []
    for name in sorted(set(re.findall(r"\.\.\.(?:\(?await )?([A-Za-z_$][\w$]*)\(", js))):
        m = re.search(r"(?m)^(?:async )?function " + re.escape(name) + r"\(.*?\n}", js, re.S)
        if m and re.search(r"(?m)^  (?:if \(.*\) |else )?return(?: null)?;", m.group(0)):
            out.append(name)
    return out


def test_spread_helpers_always_give_a_list():
    assert offenders(JS) == []


def test_it_notices():
    assert "phoneHelp" in offenders(JS.replace("navigator.standalone) return [];", "navigator.standalone) return null;"))
