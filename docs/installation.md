# Installation

readytoship needs Python 3.12 or later and has no other dependencies. It is tested on Linux
and Windows with Python 3.12 to 3.14 on every change, and on macOS with Python 3.13 only, in a
job that runs after merging and doesn't block it.

## Run it without installing

[uv](https://docs.astral.sh/uv/) downloads Python 3.12 if needed and runs the latest version:

```bash
uvx readytoship check app-release.aab
```

## pipx

[pipx](https://pipx.pypa.io) installs the command in its own environment and puts it on your
`PATH`. This is the recommended way to install a command-line tool.

```bash
pipx install readytoship
```

## uv

```bash
uv tool install readytoship
```

## pip

In a virtual environment:

```bash
python -m pip install readytoship
```

## Check the installation

```bash
readytoship --version
readytoship checks
```

`readytoship checks` lists every check. If the shell can't find `readytoship`, the directory pipx
or uv installs commands into isn't on your `PATH`; `pipx ensurepath` adds it.

## Upgrade

```bash
pipx upgrade readytoship
uv tool upgrade readytoship
python -m pip install --upgrade readytoship
```

The rule data ships with the package, so upgrading also updates the rules. See
[Versioning](versioning.md) for what changes between releases.

## From source

To work on readytoship itself, see
[Development setup](../CONTRIBUTING.md#development-setup).
