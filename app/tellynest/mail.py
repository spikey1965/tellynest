"""0.76: email for people who've forgotten their username or password.
The mail account's details are kept in /config/mail.json (mode 600), and its password is never sent back to a browser.
Only encrypted connections: port 465 is encrypted from the start, any other port has to switch to it (STARTTLS) before the sign-in."""
import json
import logging
import os
import re
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from . import db

log = logging.getLogger(__name__)
ADDRESS = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}")
KNOWN = {"gmail": ("smtp.gmail.com", 465), "icloud": ("smtp.mail.me.com", 587)}
HOUR = 3600
PER_ADDRESS, PER_VISITOR, PER_DAY = 3, 10, 40         # reset emails: to one address an hour, asked for by one visitor an hour, altogether a day
_asked = {}                                              # what -> when
_lock = threading.Lock()


def address(text):
    """The address, tidied, or "" for none. ValueError when it isn't one."""
    a = text.strip() if isinstance(text, str) else "" if text is None else "?"
    if a and (len(a) > 200 or not ADDRESS.fullmatch(a)):
        raise ValueError("That doesn't look like an email address.")
    return a


def _path():
    return os.path.join(db.DATA, "mail.json")


def saved():
    try:
        with open(_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def on():
    return bool(saved().get("password"))


def public():
    s = saved()
    return {"on": bool(s.get("password"))} | {k: s.get(k) for k in ("kind", "host", "port", "user", "sender", "link")}


def save(kind, host, port, user, password, sender, link):
    """Checked by signing in to the mail server first, so details that don't work are never kept."""
    if kind in KNOWN:
        host, port = KNOWN[kind]
        sender = user = address(user)
    elif kind != "other":
        raise ValueError("Pick your email from the list.")
    host, user, sender = (host or "").strip().lower(), (user or "").strip(), address(sender)
    if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,200}[a-z0-9])?", host) or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Give the mail server's name, like smtp.example.com, and its port.")
    if not user or len(user) > 200 or not user.isprintable() or not sender:
        raise ValueError("Give the email address to send from, and the name you sign in with.")
    link = (link or "").strip().rstrip("/").lower()
    if not re.fullmatch(r"https?://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:\d{1,5})?", link):
        raise ValueError("Type Tellynest's address like https://player.example.com, with nothing after the name.")
    old, password = saved(), (password or "").strip()
    if kind in KNOWN:
        password = re.sub(r"[\s-]", "", password) if kind == "gmail" else re.sub(r"\s", "", password)       # Google shows an app password in groups of four
    if not password and (old.get("host"), old.get("user")) == (host, user):          # a kept password never goes to another server or account
        password = old.get("password", "")
    if not password:
        raise ValueError("Type the password for this email account.")
    s = {"kind": kind, "host": host, "port": port, "user": user, "password": password, "sender": sender, "link": link}
    _done(_open(s))
    p = _path()
    with open(os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(s, f)
    os.replace(p + ".tmp", p)


def forget():
    try:
        os.remove(_path())
    except FileNotFoundError:
        pass


def _open(s):
    """Signed in to the mail server, or ValueError in plain words"""
    c = None
    try:
        safe = ssl.create_default_context()
        if s["port"] == 465:
            c = smtplib.SMTP_SSL(s["host"], 465, local_hostname="localhost", timeout=15, context=safe)
        else:
            c = smtplib.SMTP(s["host"], s["port"], local_hostname="localhost", timeout=15)
            c.starttls(context=safe)
        c.login(s["user"], s["password"])
        return c
    except smtplib.SMTPAuthenticationError:
        why = "The mail server refused that sign-in. Gmail and iCloud need an app password, not your normal one."
    except smtplib.SMTPNotSupportedError:
        why = "That mail server doesn't offer an encrypted connection on this port, so nothing was sent to it."
    except ssl.SSLError:
        why = "The mail server's security certificate couldn't be checked."
    except (smtplib.SMTPException, OSError, UnicodeError):
        why = "The mail server didn't answer. Check its name and port."
    if c:
        c.close()
    raise ValueError(why)


def _done(c):
    """Say goodbye. However the server takes that, what was sent is sent"""
    try:
        c.quit()
    except (smtplib.SMTPException, OSError):
        c.close()


def send(to, subject, text):
    s = saved()
    if not s.get("password"):
        raise ValueError("Email isn't set up.")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = f"Tellynest <{s['sender']}>", address(to), subject
    m["Date"], m["Message-ID"], m["Auto-Submitted"] = formatdate(), make_msgid(domain=s["sender"].rsplit("@", 1)[1]), "auto-generated"
    m.set_content(text)
    c = _open(s)
    try:
        c.send_message(m)
    except (smtplib.SMTPException, OSError):
        raise ValueError("The mail server wouldn't send that email.") from None
    finally:
        _done(c)


# ---------------------------------------------------------------- forgotten usernames and passwords

def _may(key, most, seconds, now):
    """Count this one, unless there have been enough lately"""
    l = _asked[key] = [t for t in _asked.get(key, []) if t > now - seconds]
    if len(l) >= most:
        return False
    l.append(now)
    return True


def forgot(to, visitor):
    """Someone typed this address on the sign-in page. They're told the same whatever happens, and no slower or quicker when there's an account."""
    to, now = address(to), time.time()
    if not to:
        raise ValueError("Type your email address.")
    if not on():
        raise ValueError("Email isn't set up here. Ask the person who runs this Tellynest.")
    with _lock:
        for k in [k for k, l in _asked.items() if not l or l[-1] < now - 24 * HOUR]:
            del _asked[k]
        if not _may("from:" + visitor, PER_VISITOR, HOUR, now):
            raise ValueError("That's a lot of tries. Wait an hour, then try again.")
    threading.Thread(target=_answer, args=(to,), daemon=True).start()


CHANGED = {"own": "You changed it yourself, in your account.", "reset": "It was changed with the link from a \"Forgot password?\" email.", "admin": "An admin of this Tellynest changed it."}


def changed(username, how):
    """Tell someone their password was changed, when they have an email address. Never holds anything up, and never says the password."""
    threading.Thread(target=_changed, args=(username, how, time.time()), daemon=True).start()


def _changed(username, how, at):
    from . import auth
    try:
        to = auth.email(username)
        if not to or not on():
            return
        nice = username[0].upper() + username[1:] if username.isalpha() else username
        send(to, "Your Tellynest password was changed", f"Hello {nice},\n\nThe Tellynest password for {username} was changed on {time.strftime('%A %-d %B at %H:%M', time.localtime(at))}.\n{CHANGED[how]}\n\n"
             f"If that's what you expected, there's nothing to do.\n\nIf it isn't, choose a new password with \"Forgot password?\" on the sign-in page: {saved()['link']}\n"
             "Then tell the person who runs this Tellynest.\n")
    except Exception as e:
        log.error("a changed-password email couldn't be sent (%s)", type(e).__name__)


def _answer(to):
    from . import auth
    try:
        names = auth.by_email(to)
        if not names:
            return
        with _lock:
            now = time.time()
            if not _may("to:" + to.lower(), PER_ADDRESS, HOUR, now) or not _may("all", PER_DAY, 24 * HOUR, now):
                return log.warning("a forgotten-password email wasn't sent: too many have been asked for lately")
        link = saved()["link"]
        each = "\n\n".join(f"Your username: {n}\nChoose a new password: {link}/#/reset/{auth.new_reset(n)}" for n in names)
        nice = [n[0].upper() + n[1:] if n.isalpha() else n for n in names]          # bob is greeted as Bob; the username line keeps it as it is
        who = " and ".join([", ".join(nice[:-1]), nice[-1]] if len(nice) > 1 else nice)
        send(to, f"Your Tellynest sign-in: {who}", f"Hello {who},\n\nSomeone asked for help signing in to Tellynest with this email address.\n\n{each}\n\n"
             f"{'The link works' if len(names) == 1 else 'Each link works'} once, for {auth.RESET_MINUTES} minutes. You only need it if you've forgotten your password.\n\n"
             "If this wasn't you, you can ignore this email. Nothing has changed.\n")
    except ValueError as e:
        log.error("a forgotten-password email couldn't be sent: %s", e)
    except Exception as e:
        log.error("a forgotten-password email couldn't be sent (%s)", type(e).__name__)
