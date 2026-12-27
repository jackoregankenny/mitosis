#!/usr/bin/env python3
"""Forget the private machine and the saved API-key file in one local server directory."""
import argparse, fcntl, os, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients"))
from mitosis import Mitosis

def forget(directory):
    os.chdir(directory)
    with open("home.lock","a") as lock:
        fcntl.lockf(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        pointer = Path("home.id")
        if pointer.exists():
            ident = pointer.read_text()
            if not re.fullmatch("[0-9a-f]{12}",ident) or not Path("machines",ident,"private").is_file():
                raise SystemExit("Cannot verify home machine. Inspect home.id before removing anything.")
            if list(Path("live").glob(ident+"-work-*.json")):
                raise SystemExit("Return active workspaces with move --back ID --end first.")
            api = Mitosis("api.sock")
            api.call("DELETE","machines/"+ident)
            pointer.unlink()
        for name in ("login","login.new"):
            Path(name).unlink(missing_ok=True)
        print("Removed local home and saved key file. Revoke provider sessions and API keys separately.")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    parser.add_argument("--delete-home-and-keys",required=True,action="store_true")
    forget(parser.parse_args().directory)
