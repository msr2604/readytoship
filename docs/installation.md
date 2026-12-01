# Installation

storeready needs Python 3.12 or newer and has no other dependencies. It runs on macOS, Linux
and Windows.

## With pipx (recommended)

[pipx](https://pipx.pypa.io) installs the command in its own environment and puts it on your
`PATH`:

```bash
pipx install git+https://github.com/msr2604/mobile-storeready
```

## With uv

```bash
uv tool install git+https://github.com/msr2604/mobile-storeready
```

## With pip

Inside a virtual environment:

```bash
python -m pip install git+https://github.com/msr2604/mobile-storeready
```

## From a clone

To work on storeready itself, install it in editable mode with the development tools:

```bash
git clone https://github.com/msr2604/mobile-storeready
cd mobile-storeready
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Check the installation

```bash
storeready --version
storeready checks
```

`storeready checks` lists every check. If the command isn't found, make sure the directory
pipx or uv installs commands into is on your `PATH` (`pipx ensurepath` sets it up).

## Upgrade

```bash
pipx upgrade storeready
```

Upgrading also updates the rule data, since it ships with the package. See
[Versioning](versioning.md) for what changes between releases.
