#!/usr/bin/env python3
"""Makes the saved machine "agent" from recipes/agent, on a server that runs already: tools/agent_machine.py DIR
It downloads about 400 MB. It uses the same recipe as mitosis build recipes/agent."""
import json, os, sys
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."); sys.path.insert(0, root + "/clients")
from mitosis import Mitosis

def build(api, recipe=root + "/recipes/agent", name="agent", show=False):
    def progress(step):
        if show: print(json.dumps(step), flush=True)
    return api.build(recipe, name=name, say=progress)

if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    os.chdir(sys.argv[1]); print(build(Mitosis("api.sock"), show=True)["id"], "is saved")
