"""Set a new password when an admin is locked out:  python -m app.reset_password <username>"""
import getpass
import sys

from app.core import accounts
from app.core.db import fetchone

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    row = fetchone("SELECT id FROM users WHERE username=?", (sys.argv[1].strip().lower(),))
    if not row:
        sys.exit("There is no such account. Accounts: " + ", ".join(u["username"] for u in accounts.list_users()))
    try:
        accounts.update_user(row["id"], {"password": getpass.getpass("New password: "), "active": True})
    except accounts.AccountError as e:
        sys.exit(str(e))
    print("Done. The app asks for another password at the next sign-in.")
