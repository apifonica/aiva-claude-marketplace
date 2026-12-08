#!/usr/bin/env python3
"""Clear the local files of the AIVA skill.

  python3 reset.py           removes $HOME/.aiva/cache and $HOME/.aiva/work
  python3 reset.py --keys    removes every profile and its stored key, and nothing else

Each form lists what it removes, then asks once in the terminal. The plain form never touches
profiles or keys; --keys is the separate, explicit action for them. Helpers in helpers/ and the
Python environment stay. Nothing on the server is touched: revoke a key in the console.
"""
import sys
from pathlib import Path
import shutil

import auth

HOME = Path.home() / ".aiva"


def confirm(word):
    if not sys.stdin.isatty():
        sys.exit("run it in your own terminal: it asks before it removes anything")
    if input(f"Type {word} to continue: ").strip() != word:
        sys.exit("nothing removed")


def reset_files():
    paths = [p for p in (HOME / "cache", HOME / "work") if p.exists()]
    if not paths:
        print("nothing to reset")
        return
    print("This removes:")
    for p in paths:
        print(f"  {p}")
    confirm("reset")
    for p in paths:
        shutil.rmtree(p)
    print("reset done; profiles and keys are kept")


def reset_keys():
    cfg = auth.load()
    names = list(cfg["profiles"])
    if not names:
        print("no profiles")
        return
    print("This removes these profiles and their keys:")
    for n in names:
        p = cfg["profiles"][n]
        where = auth._key_file(n) if p.get("storage") == "file" else f"key store {auth.service(n)}"
        print(f"  {n}  ({where})")
    confirm("delete keys")
    for n in names:
        if cfg["profiles"][n].get("storage") == "file":
            auth._key_file(n).unlink(missing_ok=True)
        else:
            try:
                auth._keyring().delete_password(auth.service(n), n)
            except Exception as e:
                print(f"  {n}: the key store did not delete the key ({type(e).__name__})", file=sys.stderr)
    auth.save({"profile": None, "profiles": {}})
    print("profiles and keys removed; revoke the keys in the console if they are no longer used")


if __name__ == "__main__":
    reset_keys() if sys.argv[1:] == ["--keys"] else reset_files()
