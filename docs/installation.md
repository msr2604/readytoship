# Installation

storeready needs Python 3.12 or later and has no other dependencies. It runs on macOS, Linux
and Windows.

## pipx

[pipx](https://pipx.pypa.io) installs the command in its own environment and puts it on your
`PATH`. This is the recommended way to install a command-line tool.

```bash
pipx install storeready
```

## uv

```bash
uv tool install storeready
```

## pip

In a virtual environment:

```bash
python -m pip install storeready
```

## Check the installation

```bash
storeready --version
storeready checks
```

`storeready checks` lists every check. If the shell can't find `storeready`, the directory pipx
or uv installs commands into isn't on your `PATH`; `pipx ensurepath` adds it.

## Upgrade

```bash
pipx upgrade storeready
uv tool upgrade storeready
python -m pip install --upgrade storeready
```

The rule data ships with the package, so upgrading also updates the rules. See
[Versioning](versioning.md) for what changes between releases.

## From source

To work on storeready itself, see
[Development setup](../CONTRIBUTING.md#development-setup).
