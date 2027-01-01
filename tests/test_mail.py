"""0.76: a forgotten username or password, by email, and the rescue command."""
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient

from tellynest import auth, backup, db, mail, main, rescue
from test_player import env, person, web  # noqa: F401

GOOD = {"kind": "gmail", "user": "tellynest@example.com", "password": "abcd efgh ijkl mnop", "link": "http://192.168.0.9:8799"}


class Quiet:
    def quit(self): pass


@pytest.fixture()
def post(monkeypatch):
    """Email is on, and what would be sent lands in a list"""
    out = []
    mail._asked.clear()
    monkeypatch.setattr(mail, "_open", lambda s: Quiet())
    mail.save("gmail", "", 0, GOOD["user"], GOOD["password"], "", GOOD["link"])
    monkeypatch.setattr(mail, "send", lambda to, subject, text: out.append((to, text, subject)))
    yield out
    mail.forget(); mail._asked.clear()


def _ask(address, out=None, n=1):
    r = TestClient(main.app).post("/api/forgot", json={"email": address})
    end = time.time() + 5
    while out is not None and len(out) < n and time.time() < end: time.sleep(.02)
    if out is None: time.sleep(.3)
    return r


def _token(text): return re.search(r"http://192\.168\.0\.9:8799/#/reset/([\w-]{43})\n", text).group(1)


def test_the_whole_way_round(web, post):
    k = person("kid", "correct-horse2")
    assert web.post("/api/people/kid/email", json={"email": "Kid@Example.com"}).json() == {"email": "Kid@Example.com"}
    c = TestClient(main.app); assert c.get("/api/forgot").json() == {"on": True}
    r = _ask("kid@example.com ", post); assert r.json() == {"ok": True} and post[0][0] == "kid@example.com" and "Your username: kid" in post[0][1]
    assert post[0][1].startswith("Hello Kid,\n") and post[0][2] == "Your Tellynest sign-in: Kid"
    t = _token(post[0][1]); assert c.post("/api/reset/check", json={"token": t}).json() == {"username": "kid"}
    assert c.post("/api/reset", json={"token": t, "password": "short"}).status_code == 400
    r = c.post("/api/reset", json={"token": t, "password": "a-brand-new-one"}); assert r.json() == {"username": "kid"} and "set-cookie" not in r.headers      # not signed in by it
    assert k.get("/api/library").status_code == 401                                                       # signed out everywhere
    assert c.post("/api/login", json={"username": "kid", "password": "correct-horse2"}).status_code == 401
    assert c.post("/api/login", json={"username": "kid", "password": "a-brand-new-one"}).status_code == 200
    assert c.post("/api/reset", json={"token": t, "password": "another-new-one"}).status_code == 400 and c.post("/api/reset/check", json={"token": t}).status_code == 410       # once


def test_nobody_can_tell_who_has_an_account(web, post):
    web.post("/api/people/kid/email", json={"email": "kid@example.com"})
    a, b = _ask("kid@example.com", post), _ask("nobody@example.com")
    assert (a.status_code, a.json()) == (b.status_code, b.json()) and len(post) == 1
    assert _ask("not an address").status_code == 400
    with db.conn() as c: stored = c.execute("SELECT hash FROM resets").fetchone()["hash"]
    assert stored != _token(post[0][1]) and len(stored) == 64                                               # only a hash is kept


def test_a_family_can_share_an_address(web, post):
    auth.set_email("boss", "us@example.com"); auth.set_email("kid", "us@example.com")
    _ask("US@example.com", post); assert len(post) == 1 and "username: boss" in post[0][1] and "username: kid" in post[0][1] and len(re.findall("#/reset/", post[0][1])) == 2 and post[0][1].startswith("Hello Boss and Kid,")


def test_links_stop_working(web, post):
    auth.set_email("kid", "kid@example.com")
    t = auth.new_reset("kid"); auth.set_password("kid", "changed-by-admin"); pytest.raises(ValueError, auth.find_reset, t)
    t = auth.new_reset("kid"); auth.set_email("kid", "new@example.com"); pytest.raises(ValueError, auth.find_reset, t)
    t = auth.new_reset("kid")
    with db.conn() as c: c.execute("UPDATE resets SET expires=?", (int(time.time()) - 1,))
    pytest.raises(ValueError, auth.find_reset, t)
    t = auth.new_reset("kid"); auth.delete("kid"); pytest.raises(ValueError, auth.find_reset, t)


def test_not_too_many(web, post):
    auth.set_email("kid", "kid@example.com")
    for _ in range(mail.PER_ADDRESS + 2): assert _ask("kid@example.com").status_code == 200
    assert len(post) == mail.PER_ADDRESS
    for _ in range(mail.PER_VISITOR): r = _ask("x@example.com", [1])
    assert r.status_code == 400 and "Wait an hour" in r.json()["detail"]


def test_lockout_and_twostep(web, post):
    """The wrong tries that led here are forgotten. A code is still asked for away from home, and "only at home" still counts"""
    c = TestClient(main.app)
    for _ in range(6): c.post("/api/login", json={"username": "kid", "password": "wrong"})
    secret = auth.twostep_start(); auth.twostep_on("kid", secret, auth._totp(secret, int(time.time() // 30)))
    c.post("/api/reset", json={"token": auth.new_reset("kid"), "password": "a-brand-new-one"})
    assert c.post("/api/login", json={"username": "kid", "password": "a-brand-new-one"}).status_code == 200
    with pytest.raises(auth.NeedCode): auth.login("kid", "a-brand-new-one", "1.2.3.4", outside=True)
    auth.twostep_off("kid")
    with db.conn() as d: d.execute("UPDATE users SET away=0 WHERE username='kid'")
    with pytest.raises(auth.NotAway): auth.login("kid", "a-brand-new-one", "1.2.3.4", outside=True)


def test_who_may_change_an_address(web, post):
    k = person("kid", "correct-horse2")
    assert k.post("/api/account/email", json={"current": "wrong", "email": "k@example.com"}).status_code == 400 and auth.email("kid") == ""
    assert k.post("/api/account/email", json={"current": "correct-horse2", "email": "k@example.com"}).status_code == 200 and k.get("/api/account/email").json() == {"email": "k@example.com", "on": True}
    assert k.post("/api/account/email", json={"current": "correct-horse2", "email": "a@b.com\nBcc: c@d.com"}).status_code == 400
    for u, b in (("/api/people/boss/email", {"email": "k@example.com"}), ("/api/settings/mail", GOOD), ("/api/settings/mail/test", {"to": "k@example.com"}), ("/api/settings/mail/off", {})):
        assert k.post(u, json=b).status_code == 403, u
    assert k.get("/api/settings/mail").status_code == 403 and web.post("/api/people/boss/email", json={"email": "b@example.com"}).status_code == 400      # your own takes your password
    assert web.post("/api/people/kid/email", json={"email": ""}).json() == {"email": ""}


def test_details_are_kept_private(web, post):
    d = web.get("/api/settings/mail"); assert "abcdefgh" not in d.text and d.json()["on"] and d.json()["host"] == "smtp.gmail.com" and d.json()["link"] == GOOD["link"] and {p["username"] for p in d.json()["people"]} == {"boss", "kid"}
    p = os.path.join(db.DATA, "mail.json"); assert os.stat(p).st_mode & 0o777 == 0o600 and json.load(open(p))["password"] == "abcdefghijklmnop"
    same = GOOD | {"password": ""}; assert web.post("/api/settings/mail", json=same).status_code == 200                       # kept
    r = web.post("/api/settings/mail", json=same | {"kind": "other", "host": "mail.evil.example", "port": 465, "sender": "a@example.com"})
    assert r.status_code == 400 and "password" in r.json()["detail"]                                                      # never to another server
    assert web.post("/api/settings/mail", json=GOOD | {"link": "http://x.example/#/reset"}).status_code == 400
    web.post("/api/settings/mail/off", json={}); assert not os.path.exists(p) and TestClient(main.app).get("/api/forgot").json() == {"on": False}
    assert _ask("kid@example.com").status_code == 400


def test_backups_carry_the_address_not_the_links(web, post):
    auth.set_email("kid", "kid@example.com"); t = auth.new_reset("kid")
    name = backup.make(); raw = open(os.path.join(backup.folder() if hasattr(backup, "folder") else os.path.join(db.DATA, "backups"), name if isinstance(name, str) else name["name"]), "rb").read()
    auth.set_email("kid", ""); auth.new_reset("boss"); backup.restore(raw, "boss")
    assert auth.email("kid") == "kid@example.com"; pytest.raises(ValueError, auth.find_reset, t)
    with db.conn() as c: assert not c.execute("SELECT 1 FROM resets").fetchone()


# ---- a real, small mail server
def _server(cert=None, starttls=False):
    """Says what it was sent. cert: encrypted from the start"""
    s, seen = socket.create_server(("127.0.0.1", 0)), []

    def talk():
        while True:
            try: c, _ = s.accept()
            except OSError: return
            try:
                if cert:
                    x = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); x.load_cert_chain(*cert); c = x.wrap_socket(c, server_side=True)
                f = c.makefile("rwb"); say = lambda t: (f.write(t.encode() + b"\r\n"), f.flush()); say("220 hi"); body = False
                for line in f:
                    line = line.decode().rstrip("\r\n"); seen.append(line)
                    if body: body = line != "."; body or say("250 ok")
                    elif line.startswith("ehlo"): say("250-x\r\n250 AUTH PLAIN")
                    elif line.startswith("AUTH"): say("235 ok")
                    elif line.lower() == "data": body = True; say("354 go")
                    elif line.lower() == "quit": say("250 odd goodbye"); break
                    else: say("250 ok")
            except (OSError, ssl.SSLError): pass
            c.close()
    threading.Thread(target=talk, daemon=True).start()
    return s, s.getsockname()[1], seen


def _details(port): return {"kind": "other", "host": "localhost", "port": port, "user": "u", "password": "pw-secret", "sender": "t@example.com", "link": "http://h"}


def test_nothing_is_sent_unencrypted():
    s, port, seen = _server()
    with pytest.raises(ValueError, match="encrypted"): mail._open(_details(port))
    s.close(); assert seen and not any(l.startswith("AUTH") for l in seen)


def test_a_real_send(web, tmp_path, monkeypatch):
    key, crt = str(tmp_path / "k"), str(tmp_path / "c")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", crt, "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
    s, port, seen = _server((crt, key)); d = _details(465); real = mail.smtplib.SMTP_SSL
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", lambda host, p, **k: real(host, port, **k))
    with pytest.raises(ValueError, match="certificate"): mail._open(d)                       # one nobody vouches for
    assert not any(l.startswith("AUTH") for l in seen)
    trust = ssl.create_default_context(cafile=crt); monkeypatch.setattr(mail.ssl, "create_default_context", lambda: trust)
    r = web.post("/api/settings/mail", json=_details(465) | {"link": "http://192.168.0.9:8799"}); assert r.status_code == 200, r.text
    assert web.post("/api/settings/mail/test", json={"to": "me@example.com"}).status_code == 200
    text = "\n".join(seen); s.close(); mail.forget()
    assert "To: me@example.com" in text and "From: Tellynest <t@example.com>" in text and "Subject: A test from Tellynest" in text and "ehlo localhost" in text


# ---- the rescue command
def _run(monkeypatch, args, typed, tty=True):
    typed = iter(typed); monkeypatch.setattr(rescue.sys.stdin, "isatty", lambda: tty, raising=False)
    monkeypatch.setattr("builtins.input", lambda *_: next(typed)); monkeypatch.setattr(rescue.getpass, "getpass", lambda *_: next(typed))
    return rescue.main(args)


def test_rescue(web, monkeypatch, capsys, tmp_path):
    for _ in range(6): r = TestClient(main.app).post("/api/login", json={"username": "boss", "password": "wrong"})
    assert "Too many" in r.json()["detail"]
    assert _run(monkeypatch, [], ["BOSS", "rescued-pass-1", "rescued-pass-1"]) is None
    out = capsys.readouterr().out; assert "boss (admin)" in out and "  kid\n" in out and "Sign in as boss" in out and "rescued" not in out
    assert web.get("/api/library").status_code == 401 and person("boss", "rescued-pass-1").get("/api/library").status_code == 200
    for args, typed, why in (([], ["nobody"], "no account"), (["boss"], ["one-password", "another-password"], "didn't match"), (["boss"], ["short", "short"], "10 or more")):
        assert why in _run(monkeypatch, args, typed)
    assert _run(monkeypatch, [], [""]) is None and "docker exec -it" in _run(monkeypatch, [], [], tty=False)
    assert person("boss", "rescued-pass-1").get("/api/library").status_code == 200                       # none of those changed it
    monkeypatch.setattr(db, "DATA", str(tmp_path / "empty")); assert "no player.db" in rescue.main([]) and not (tmp_path / "empty").exists()
