# Dotfiles and everyday CLI tools

## Why care?

Your laptop dies on a Monday. The new one arrives on Wednesday. How long until you can work again: one hour, or two days of "where was that setting"? And when you change your tmux config on one machine, how does the other machine get it?

The answer is a **dotfiles repository**: all config files in git, plus a script that installs the tools and links the files into place. This page shows how the example setup in this chapter does it, how the linking really works, and where it can fail. Then it covers the small CLI tools that make the rest of the day faster.

## The idea: one repository, linked into place

The config files live in the dotfiles repository. Your home folder doesn't hold copies; it holds **symlinks** (symbolic links: small files that point to another path) to the files in the repository. When you change a file in the repository, every link shows the new version. To set up a new machine, clone the repository and create the links.

```mermaid
flowchart LR
    subgraph Repo ["dotfiles repo (git)"]
        R1["stow/.config/tmux/"]
        R2["stow/.config/zsh/.zshrc"]
        R3["stow/.config/homebrew/Brewfile.*"]
    end
    subgraph Home ["$HOME"]
        H1["~/.config/tmux → repo"]
        H2["~/.config/zsh/ (real dir)<br/>.zshrc → repo<br/>.zcompdump (local)"]
    end
    R1 -.symlink.- H1
    R2 -.symlink.- H2
    B["brew bundle<br/>(installs tools)"] --> Home
```

The example setup's `install.sh` runs stages in order: create the XDG folders, install requirements with Homebrew, apply platform system defaults, link config with **GNU stow**, build the `dot` CLI, install the package profile, and set zsh as the login shell. Each stage is also a `make` target (`make stow`, `make packages`, ...).

## Under the hood: stow is a symlink farm manager

**GNU stow** takes a folder (a "package") and creates symlinks in a target folder, so that the target looks like it contains the package's files. It never copies. Install it with `brew install stow` (macOS and Linux) or from your distribution (`sudo apt install stow`, `sudo dnf install stow`, `sudo pacman -S stow`); it works the same everywhere. Here it is in a scratch folder:

```text
$ stow --dir=dotfiles/stow/.config --target=home/.config -v .
LINK: tmux => ../../dotfiles/stow/.config/tmux
LINK: zsh => ../../dotfiles/stow/.config/zsh
```

Note what happened: stow linked the **whole folders**, not each file. This is called **tree folding**: if a target folder doesn't exist yet, one symlink to the whole folder is the smallest solution. The links are **relative** (`../../`), so they keep working if you move both folders together.

Folding has a side effect. Anything a program writes into `~/.config/zsh/` would now land **in your git repository**: `.zcompdump`, history, caches. The fix is to create the real folder first. Then stow must "unfold" and link each file:

```text
$ mkdir -p home/.config/zsh   # make it a real directory first
$ stow --dir=dotfiles/stow/.config --target=home/.config -v .
LINK: tmux => ../../dotfiles/stow/.config/tmux
LINK: zsh/.zshrc => ../../../dotfiles/stow/.config/zsh/.zshrc
```

That is exactly why the example setup's `setup/stow.sh` starts with a list of `mkdir -p` lines (`~/.config/zsh`, `~/.config/codex`, `~/.local/share/scripts`, ...) before it calls stow. After an install, `~/.config/tmux`, `~/.config/nvim` and `~/.config/ghostty` are folded symlinks into the repo, while `~/.config/zsh` and `~/.config/git` are real folders with one link per file. `~/.config/git` also holds a `platform.gitconfig` that is **not** a link: the install script writes it per machine (the credential helper differs between macOS and Linux) and the shared `config` includes it.

The example setup calls stow once per top-level target (`stow/.config` → `~/.config`, `stow/.local` → `~/.local`, `stow/.ssh` → `~/.ssh`, ...), so `~/.config` itself always stays a real folder. Only `~/.zshenv` is linked by hand with `ln -Ffs`, because it must live directly in `$HOME`.

### Conflicts, and why `--adopt` is dangerous

If a real file is already where stow wants a link, stow stops. Nothing is changed:

```text
$ stow --dir=dotfiles/stow/.config --target=home/.config .
WARNING! stowing . would cause conflicts:
  * cannot stow ../../dotfiles/stow/.config/tmux/tmux.conf over existing target tmux/tmux.conf since neither a link nor a directory and --adopt not specified
All operations aborted.
exit: 1
```

The error suggests `--adopt`. Read what it does before you use it:

```text
$ stow --dir=dotfiles/stow/.config --target=home/.config --adopt -v .
MV: tmux/tmux.conf -> ../../dotfiles/stow/.config/tmux/tmux.conf
LINK: tmux/tmux.conf => ../../../dotfiles/stow/.config/tmux/tmux.conf
LINK: zsh => ../../dotfiles/stow/.config/zsh
$ cat dotfiles/stow/.config/tmux/tmux.conf
set -g prefix C-b   # old local file
```

`--adopt` **moves the local file into your repository**, over the version in git, and then links it. Your own `set -g prefix C-a` is gone from the working tree, replaced by the machine's old file. It's only safe if you run `git diff` right after and restore what you want (`git restore`). The example setup avoids the question: `make backup` moves conflicting files out of `$HOME` into `./backups` before stowing, and `make restore` brings one back.

## Homebrew Brewfiles: the tool list as code

Config is half of a machine. The other half is the tools. **`brew bundle`** reads a `Brewfile`, a small Ruby file with one line per package:

```ruby
brew "ripgrep"
brew "tmux"
brew "zinit"
cask "ghostty"
cask "font-iosevka-nerd-font"
```

| Command                       | Does                                              |
| ----------------------------- | ------------------------------------------------- |
| `brew bundle install`         | Install everything in the Brewfile that's missing |
| `brew bundle check`           | Exit 0 if everything is installed                 |
| `brew bundle cleanup --force` | Uninstall what is **not** in the Brewfile         |
| `brew bundle dump`            | Write a Brewfile from what's installed now        |

Homebrew runs on macOS and Linux, with a different prefix on each: `/opt/homebrew` on Apple Silicon Macs, `/usr/local` on Intel Macs, and `/home/linuxbrew/.linuxbrew` on Linux. `brew` lines work on both. `cask` lines install macOS apps (`.app` bundles and similar), so on Linux most of them don't apply. A Brewfile is Ruby, so you can guard such lines:

```ruby
cask "ghostty" if OS.mac?
brew "xclip" if OS.linux?
```

The example setup has two layers:

1. **`Brewfile.requirements`** per platform (darwin, linux): tools the config needs to work at all (zsh, tmux, neovim, stow, fzf, zinit, ...).
2. **Profiles**: `Brewfile.personal`, `Brewfile.work`, `Brewfile.wsl`. On first install you pick one with fzf. The script links it to `~/.local/share/homebrew/Brewfile` and merges the requirements into it, under a header `# required packages -- do not edit`.

`.zshenv` sets `HOMEBREW_BUNDLE_FILE_GLOBAL` to that path, so `brew bundle --global` always means "this machine's profile". Here is the check on a WSL2 install, where the link points to `Brewfile.wsl`:

```text
$ brew bundle check --global
==> Downloading Homebrew API data
✔︎ JSON API packages.x86_64_linux.jws.json
Warning: Calling HOMEBREW_BUNDLE_FORCE_INSTALL_CLEANUP is deprecated! Use `brew bundle cleanup --force` after `brew bundle install` instead.
Warning: Calling HOMEBREW_REQUIRE_TAP_TRUST is deprecated! Use the default behaviour instead.
The Brewfile's dependencies are satisfied.
```

Everything is installed. Homebrew also reports that two variables in `.zshenv` are now deprecated. Config becomes outdated, even when nothing breaks.

## One repository, three platforms

The same files must work on macOS, on Linux and in WSL2. Most config is the same everywhere. For the parts that differ, branch on the platform at run time instead of keeping separate copies. In zsh, `$OSTYPE` starts with `darwin` on macOS and `linux` on Linux (and in WSL2). In `sh` scripts, `uname -s` prints `Darwin` or `Linux`. WSL2 sets `WSL_DISTRO_NAME`, so you can tell it apart from native Linux:

```sh
# Find Homebrew wherever it is installed.
for brew in /opt/homebrew/bin/brew /usr/local/bin/brew /home/linuxbrew/.linuxbrew/bin/brew; do
  if [[ -x $brew ]]; then eval "$($brew shellenv)"; break; fi
done

# Pick the clipboard tool for this platform.
case $OSTYPE in
  darwin*) alias copy=pbcopy ;;
  linux*)
    if [[ -n $WSL_DISTRO_NAME ]]; then alias copy=clip.exe
    elif [[ -n $WAYLAND_DISPLAY ]]; then alias copy=wl-copy
    else alias copy='xclip -selection clipboard'
    fi ;;
esac
```

Scripts in the repository also meet the BSD and GNU differences you saw on the other pages: `stat -f` vs `stat -c`, `stty -f` vs `stty -F`, `sed -i ''` vs `sed -i`, `date -v` vs `date -d`. Either write commands that work on both, or install the GNU tools on macOS (`brew install coreutils gnu-sed`, which adds them with a `g` prefix: `gstat`, `gsed`).

## Private overlays and secrets

A public dotfiles repository can't hold your name, email, work hosts or keys. The example setup keeps a **private overlay**: a second (private) repository, stowed to `~/.config/private/`. The public git config includes it:

```ini
# we recommend setting user and email in a private repository
# that uses stow to symlink to here
[include]
	path = ~/.config/private/git/config
```

The same method holds the SSH `allowed_signers` file for commit signing. If the include target doesn't exist, git silently skips it, so the public repo works alone too.

The rules for secrets:

- **Never** commit tokens, keys or passwords, not even "for a moment": git keeps history, and forks and caches keep copies. (The [Git chapter](../git/index.md) shows how hard real removal is.)
- Put secrets in a password manager, a hardware key, or the OS keychain (the macOS Keychain, or the Secret Service on a Linux desktop, such as GNOME Keyring). The example setup uses `gh auth git-credential` for HTTPS and FIDO2 security keys for SSH, so there is no secret file to leak.
- Machine-specific values go in generated, uncommitted files (like `platform.gitconfig`) or `*.local` files that `.gitignore` excludes.

## The everyday CLI tools

All of these are in the example setup's `Brewfile.requirements`. Most Linux distributions package them too. On Debian and Ubuntu two names differ: `fd` is the `fd-find` package with the command `fdfind`, and `bat` installs the command `batcat`. For each tool: the problem it solves, and one thing most people don't know.

### ripgrep (`rg`): search that knows your project

`grep -r` searches everything. `rg` reads `.gitignore`, skips hidden files and binary files, and searches in parallel. A scratch repo with `node_modules/` in `.gitignore` and a hidden `.env`:

```text
$ command grep -r TODO . | command grep -v '^./.git/' | sort
./.env:TODO: secret
./node_modules/lib/x.js:TODO: vendored
./src/main.go:func TODO() {}
$ rg TODO
src/main.go:func TODO() {}
$ rg --hidden TODO
.env:TODO: secret
src/main.go:func TODO() {}
$ rg -uu TODO
.env:TODO: secret
node_modules/lib/x.js:TODO: vendored
src/main.go:func TODO() {}
```

**Tip:** each `-u` removes one filter. `-u` = also ignored files, `-uu` = also hidden, `-uuu` = also binary. When `rg` "can't find" something you know is there, it's usually ignored. Add `-uu` before you look further.

### fd: `find` with better defaults

`fd -e go` finds Go files, respects `.gitignore` like `rg`, and uses smart case. **Tip:** `fd` is fast enough to feed other tools: `fd -e go -x gofumpt -l {}` runs a command per result, in parallel.

### fzf: a generic filter

fzf is not "a file finder". It reads **any** list of lines and lets you pick some. That's why it appears everywhere in the example setup: `Ctrl+R` history search, fzf-tab completion, the Brewfile picker, `tmux-fzf-url`. Its matching works without the UI too:

```text
$ printf 'cmd/ordersd/main.go\ninternal/order/service.go\ninternal/storage/memory/memory.go\nREADME.md\n' | fzf --filter 'ord serv'
internal/order/service.go
$ printf 'cmd/ordersd/main.go\ninternal/order/service.go\ninternal/storage/memory/memory.go\nREADME.md\n' | fzf --filter "'memory .go$"
internal/storage/memory/memory.go
```

**Tip:** the query is a small language. Spaces mean AND; `'word` means exact match; `^` and `$` anchor; `!` negates. `--filter` makes fzf usable in scripts and tests.

### bat: `cat` with syntax highlighting

`bat file.go` shows line numbers, colours and git changes. **Tip:** when its output is piped, bat behaves like plain `cat`, so `bat` in scripts is safe. It's also the preview engine of many fzf setups.

### delta: a better diff pager

delta renders git diffs with syntax highlighting, line numbers and side-by-side mode. In the example setup it is **lazygit's** pager only (`delta --dark --paging=never --line-numbers ...` in `lazygit/config.yml`); `git config core.pager` is not set, so plain `git diff` uses `less`. **Tip:** to use it for git too, set `core.pager = delta` and `interactive.diffFilter = delta --color-only` (the second one adds colour to `git add -p`).

### lazygit: git in a TUI

lazygit shows status, branches, log and stashes in panels; staging lines, interactive rebase and cherry-picks become single keys. This config opens files in the **existing** Neovim (`editPreset: "nvim-remote"`) and uses delta's hyperlinks to jump from a diff line straight into the editor.

### zoxide: `cd` that learns

zoxide records every folder you visit and ranks them by **frecency** (frequency plus recency). The example setup runs `zoxide init --cmd cd zsh`, which **replaces `cd`**: `cd ord` jumps to the best match for "ord". A real database with three folders:

```text
$ zoxide query --list --score
  12.0 /tmp/demo/Repos/orders-service
   4.0 /tmp/demo/Repos/dotfiles
   4.0 /tmp/demo/Repos/orders-client
$ zoxide query ord
/tmp/demo/Repos/orders-service
$ zoxide query ord cli
/tmp/demo/Repos/orders-client
```

**Tip:** several words must match in order, and the last word must match the last path part. `cd ord cli` finds `orders-client` even though `orders-service` has a higher score. A normal path (`cd ./x`, `cd ..`) still works like the builtin.

### direnv: env vars per folder

direnv loads an `.envrc` when you enter a folder and unloads it when you leave, through a shell hook (the same `precmd` idea as `mise activate`). **Tip:** it refuses to load a changed `.envrc` until you run `direnv allow`, the same trust idea as `mise trust`. In the example setup it overlaps with mise's `[env]` (see [mise](mise.md#mise-next-to-homebrew-fnm-direnv-and-asdf)).

### yazi and gh

- **yazi** is a terminal file manager with previews (images through the passthrough you saw in [tmux](tmux.md#clipboard-and-passthrough)). The `y` function in `.zshrc` starts it with `--cwd-file` and `cd`s to the folder you were in when you quit: a child process can't change its parent's folder, so it writes the path to a file and the shell function does the `cd`.
- **gh** is GitHub's CLI: PRs, issues, Actions logs, and `gh auth git-credential` as git's credential helper. In the example setup `gh` is an alias for `gh-switch-user`, another `dot` applet that wraps `gh`.

## Traps

- **Tree folding into the repo.** If stow folds a folder that programs write into, their files land in git. Create real folders first (as `setup/stow.sh` does), and add generated files to `.gitignore`.
- **`--adopt` overwrites your repo.** It moves local files into the repository. Run `git diff` immediately after, every time.
- **Paths that disagree.** The git config includes `agent.gitconfig` (which turns signing off for agent worktrees) for `~/.cache/agent/worktrees/**`. `tmux-session end` and the Neovim session picker use the same folder. But the agent rules file said `~/.cache/agents/worktrees` (plural), so agents created worktrees where none of those tools looked. One letter, and three features silently did nothing. The fix was to make `~/.cache/agent/worktrees` the single rule. When you write a path in several places, put it in one variable, or at least grep for every copy. (The include had a second bug, `gitdir:` instead of `worktree:`; see [Config, hooks and signing](../git/config-hooks-signing.md).)
- **Deprecated settings.** Homebrew deprecated `HOMEBREW_REQUIRE_TAP_TRUST` (tap trust is now the default) and `HOMEBREW_BUNDLE_FORCE_INSTALL_CLEANUP` (use `brew bundle cleanup --force` after `brew bundle install`). The first one could be deleted. The second one changes what `install` uninstalls, so replacing it is a decision, not a search-and-replace. Read warnings after updates; they're cheap to fix now and confusing later.
- **Platform differences.** The terminfo folder layout (`78/` on macOS, `x/` on Linux; see [Terminal and shell](terminal-and-shell.md#traps)) is one example. Others: casks that don't install on Linux, GNU flags that BSD tools on macOS reject, and a different Homebrew prefix per platform. A dotfiles repo used on two OSes needs a test on both.

## Check yourself

??? question "1. You stow a package and later find `.zcompdump` in `git status` of your dotfiles repo. What happened, and how do you prevent it?"

    stow folded the folder: `~/.config/zsh` became one symlink to the repo folder, so zsh wrote its
    cache into the repo. Unstow, `mkdir -p ~/.config/zsh`, stow again: now only the files are links.

??? question "2. What exactly does `stow --adopt` do with a conflicting file?"

    It moves the existing file from the target into the package (your repo), replacing the repo's
    version in the working tree, and then creates the symlink. Check `git diff` afterwards.

??? question "3. How does the example setup keep your name and email out of the public dotfiles?"

    The public git config has `[include] path = ~/.config/private/git/config`. A private repository,
    stowed to `~/.config/private`, provides that file. Git skips the include if it's missing.

??? question "4. `rg password` finds nothing, but you know the word is in a file under `build/`. Why?"

    `build/` is probably in `.gitignore`, and `rg` respects it. Use `rg -u password` (or `-uu` for
    hidden files too).

??? question "5. Why does yazi's `y` wrapper write the folder to a temporary file?"

    A child process can't change the working directory of its parent shell. yazi writes the last
    folder to a file; the shell function reads it and runs `cd` in the shell itself.

## Recap

- A dotfiles repo plus an install script makes a machine reproducible: tools from Brewfiles, config from symlinks.
- GNU stow creates relative symlinks and folds whole folders when it can. Create real folders first where programs write files.
- `--adopt` moves local files into your repo. Check `git diff` after.
- Keep personal and secret data in a private overlay or a keychain, included at run time, never committed.
- Small tools add up: `rg` and `fd` respect `.gitignore`, fzf filters any list, zoxide learns your folders, delta and lazygit make git readable.
- Config becomes outdated without warning: deprecated variables, mismatched paths, platform differences. Run the checks (`brew bundle check`, `mise doctor`, `:checkhealth`) now and then.

## You finished the Toolbox

You now know what sits between your keyboard and your code: the terminal and its PTY, zsh and its start-up files, tmux as a server, Neovim as a language and a platform, mise for per-project tools, and the dotfiles repository that ties it together.

One tool is missing, and it is the most important one: the one that holds your code's history. Continue with the [Git chapter](../git/index.md), which opens up `.git` and shows the objects inside.
