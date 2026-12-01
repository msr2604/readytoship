# Installation

readytoship needs Python 3.12 or later and has no other dependencies. It runs on macOS, Linux
and Windows.

## Homebrew

On macOS (or Linux with Homebrew), install from the readytoship tap:

```bash
brew install msr2604/tap/readytoship
```

Homebrew installs its own Python for readytoship, so you don't need one.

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
brew upgrade readytoship
pipx upgrade readytoship
uv tool upgrade readytoship
python -m pip install --upgrade readytoship
```

The rule data ships with the package, so upgrading also updates the rules. See
[Versioning](versioning.md) for what changes between releases.

## From source

To work on readytoship itself, see
[Development setup](../CONTRIBUTING.md#development-setup).
