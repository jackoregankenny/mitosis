# Saved machines

Set a machine up once. Save it. Then start as many ready copies as you like.

```sh
./out/mitosis serve ~/machines out/vmlinuz out/initrd.gz --disk out/disk   # leave this running

```

In another terminal at the checkout root:

```sh
export PATH="$PWD/out:$PATH"
mitosis build recipes/blender                  # once: installs Blender, tries it, saves it
M=$(mitosis new blender --env TEXT=hello)      # a copy with Blender in it
mitosis exec $M 'blender -b --factory-startup -P scene.py -- out.png'
mitosis get $M out.png > hello.png
mitosis end $M
```

`mitosis` is `./out/mitosis` here. The commands look for the server in `~/machines`. Say `--in DIR`, or set `MITOSIS_DIR`, if it is somewhere else.

## Commands

| | |
|---|---|
| `mitosis build FOLDER` | makes a saved machine from `FOLDER/recipe.json`. `--again` replaces the old one |
| `mitosis saved` | lists them, with their size |
| `mitosis new NAME` | starts a copy and prints its ID. `--count 5` starts five |
| `mitosis exec ID COMMAND` | runs something in it. One argument goes to a shell, several run as they are |
| `mitosis get ID FILE` | prints a file from it |
| `mitosis save ID NAME` | saves a running machine under a name |
| `mitosis machines` | lists the machines |
| `mitosis end ID` | ends one |
| `mitosis forget NAME` | deletes a saved machine. Copies that are running carry on |

`new` and `save` also take `--env NAME=VALUE`, `--cwd DIR`, `--port PORT`, `--net` and `--ttl SECONDS`.

## Save one by hand

```sh
M=$(mitosis new base --net)
mitosis exec $M 'apk add git && git config --global user.name me'
mitosis save $M with-git --env MODE=test --cwd /root
mitosis new with-git
```

Everything is saved: files, memory, and programs that are running.

## What a saved machine remembers

- `env`: every command in every copy sees it.
- `cwd`: the folder that commands start in.
- `ports`, internet and `ttl`: what a copy gets if you do not say.

A copy can have its own: `mitosis new blender --env SIZE=640x360`. A single command can too, and it wins over both.
Forks of a copy keep what the copy had. So does saving it again. Restarting the server changes nothing.

E2B's packages work too: `Sandbox.create("blender", envs={...})`. They get `env` and `cwd`. Time, ports and internet go by
E2B's own rules there. Commands run as `user`, so the folder must let that user write.

## Keys and passwords

What you save in `env` is in the saved machine's files and memory, and every copy can read it.

So do not save keys. Give them to the copy that needs them:

```sh
mitosis new blender --env API_KEY              # takes the value from your shell, so it is not in your history
```

If you then save or fork that copy, the key goes along.
Lists show the names in `env`, never the values. The files that hold them can be read by your user only.

## Recipes

A folder with a `recipe.json`:

```json
{
  "steps": ["apk add --no-cache python3 py3-numpy"],
  "env": ["PYTHONUNBUFFERED=1"],
  "cwd": "/work",
  "files": [{"from": "main.py", "to": "/work/main.py"}],
  "warm": "python3 -c 'import numpy'",
  "check": "python3 main.py"
}
```

| | |
|---|---|
| `steps` | run in order, as root, in `/root`, with internet |
| `files` | copied in before the steps. `mode` is `"644"` unless you say. They must be in the recipe's folder. All together up to about 3 MB; download bigger ones in a step |
| `env`, `cwd`, `ports`, `internet`, `ttl_s` | what the saved machine remembers. `internet` is about the copies; it is off unless you say |
| `warm` | runs last. What it leaves in memory is saved, so copies start fast. It can leave a server running |
| `check` | runs in a fresh copy. If it fails, nothing is saved |
| `from` | the saved machine to start from (`base`) |
| `memory_mb` | how much memory it needs. Too much is refused: machines have 512 MB for now |
| `name` | the folder's name unless you say |
| `about` | a note for people |

A recipe can use any file in its folder. Links are refused, including for `recipe.json`.
If the recipe names a parent other than `base`, say `--from NAME` too, or `api.build(folder, from_="NAME")`.
That gives the recipe everything in the parent, including files, memory and every value in `env`. Steps can send it all over the internet.

The build and check share two hours. If a step fails, you see the end of its output. The server does not log it.
We mask literal values from `env` in that output to help with slips. **This is no protection.** A command can print a key in pieces or in a different form.

## The recipes here

| | What is in it | Try | Disk | Memory |
|---|---|---|---:|---:|
| `python` | Python 3.14, numpy 2.5 | `python3 -c 'import numpy; print(numpy.arange(5).sum())'` | 471 MB | 242 MB |
| `blender` | Blender 5.2, a small scene that draws `$TEXT` | `blender -b --factory-startup -P scene.py -- out.png` | 1.2 GB | 521 MB |
| `godot` | Godot 4.7, a small script | `godot --headless --script main.gd` | 560 MB | 351 MB |

These are sizes on this Mac's drive. About 380 MB of each disk is the plain system, which all of them share.

These are the versions we saw on 2026-12-26. Alpine replaces old package versions in its repositories, so a new build may differ. Godot is only in Alpine's `edge/testing`, so parts of that machine come from `edge`.

**There is no GPU.** Blender draws with Cycles on one CPU. Eevee is not tried. Small pictures are fine in 512 MB; a big scene needs more.

The disk of a machine is 4 GB.

## Numbers

One run on an M4 Pro, on wall power, with other work going on. The middle of five tries.

| | Building it, once | New copy, and its first answer | 8 copies at once |
|---|---:|---:|---:|
| `import numpy` | 2.1 s | 0.06 s | 0.08 s |
| `godot --version` | 7.4 s | 0.04 s | 0.05 s |
| a Godot script | | 0.17 s | 0.23 s |
| `blender --version` | 34 s | 0.24 s | 0.7 s |
| a 160x90 picture with Blender | | 1.0 s | 2.4 s |

Most of a build is downloading, so it depends on your internet: Blender took 19 to 32 s.

Copies share memory only until they use it. A Python copy took 27 MB here, Godot 62 MB, and Blender 540 to 590 MB while
drawing. So 8 Blenders at once want about 4.5 GB.

## From a program

```python
from pathlib import Path
from clients.mitosis import Mitosis
api = Mitosis(str(Path.home() / "machines/api.sock"))
api.build("recipes/blender", say=print)
m = api.create("blender", env={"TEXT": "hello"})
m.sh("blender -b --factory-startup -P scene.py -- out.png")
png = m.read("out.png")
m.snapshot("mine", env={"SIZE": "640x360"})
```

The name `base` belongs to the server. Neither MCP nor E2B can save over it. Snapshots and forks accept `durable: true` over the control API. It also flushes the saved settings.

Over HTTP: `POST /v1/machines` and `…/fork` take `env` (a list of `NAME=VALUE`) and `cwd`. `…/snapshot` takes those and `ports`
(numbers), `internet` and `ttl_s`. `POST /v1/build` takes a recipe with its name, each file's contents as `base64`. Put caller options in the URL, e.g. `/v1/build?from=python&replace=true`. A recipe cannot set `replace`. It answers one line of JSON per step; the last has `saved` or `error`. `GET /v1/snapshots` has the sizes.
