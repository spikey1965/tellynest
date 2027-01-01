"""Locked out? Run this on the server. It lists the accounts and sets a new password:
  docker exec -it tellynest python3 -m tellynest.rescue
You type the password here. It isn't shown or kept anywhere, and that account is signed out on every device."""
import getpass
import os
import sys

from . import auth, db


def main(argv):
    if not os.path.exists(os.path.join(db.DATA, "player.db")):          # opening it would make an empty one
        return f"There's no Tellynest here: {db.DATA} has no player.db."
    with db.conn() as c:
        names = [(r["username"], r["role"]) for r in c.execute("SELECT username, role FROM users WHERE parent IS NULL ORDER BY role, username")]
    if not names:
        return "There are no accounts yet. Open Tellynest in a browser to make the first one."
    print("Accounts:")
    for n, role in names:
        print(f"  {n}" + (" (admin)" if role == "admin" else ""))
    if not sys.stdin.isatty():
        return "To set a new password, run this again with: docker exec -it"
    try:
        want = (argv[0] if argv else input("\nWhose password do you want to change? (Enter to stop) ")).strip()
        if not want:
            return print("Nothing was changed.")
        name = next((n for n, _ in names if n.lower() == want.lower()), None)
        if not name:
            return f"There's no account called {want}. Nothing was changed."
        a = getpass.getpass(f"New password for {name} (10 or more characters, nothing shows as you type): ")
        if a != getpass.getpass("The same again: "):
            return "They didn't match. Nothing was changed."
        auth.set_password(name, a)
        with db.conn() as c:
            c.execute("DELETE FROM login_fail")          # the wrong tries that led here would keep them out a while longer
    except ValueError as e:
        return f"{e} Nothing was changed."
    except (EOFError, KeyboardInterrupt):
        return "\nStopped. Nothing was changed."
    print(f"Done. Sign in as {name} with the new password.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
