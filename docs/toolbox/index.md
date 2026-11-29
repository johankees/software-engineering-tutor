# Toolbox

The tools you touch every minute: terminal, shell, tmux, Neovim, mise and your dotfiles.

## Why the toolbox matters

You can write good Go in any editor. But small delays in your tools add up. Look at what a normal day really is:

- You jump between files, tests, logs and a terminal **hundreds of times**.
- You run the same five commands again and again.
- You SSH into a box, the Wi-Fi drops, and your long-running job dies with the connection.
- A new laptop arrives, and you lose two days before your setup "feels right" again.
- A teammate says "works on my machine", and the reason is a different Go version.

Each of these costs only a few seconds or a few minutes. Together they cost hours every week, and they break your **flow**: the state of full focus where you can keep the whole problem in mind. A good toolbox does three things:

1. **Keeps your hands on the keyboard.** No reaching for the mouse, no hunting for windows.
2. **Survives failures.** A dropped SSH session or a closed laptop lid doesn't lose your work.
3. **Is reproducible.** The setup lives in a git repository. A new machine is one command away, and every project pins its own tool versions.

This chapter is not a cheat sheet. You have used these tools before. Here we open them up: what a PTY is, why tmux is a client and a server, how Neovim talks to `gopls`, how mise changes your `PATH` before every prompt. When you know how a tool works, you no longer need to memorise keys: you can _predict_ what it will do.

## The stack, from screen to code

Every page uses one example setup: a set of dotfiles with Ghostty, zsh, tmux, Neovim and mise, installed with Homebrew. It is an example, not the rule. The point is to understand _why_ each choice exists, so you can make your own.

The pages work on three platforms: Linux, macOS, and Windows through WSL2 (a Linux system that runs inside Windows). Where a command or a default differs, the page says how.

```mermaid
flowchart TB
    G["terminal emulator (Ghostty, WezTerm, ...)<br/>draws text, sends key bytes"] -->|"PTY (kernel)"| Z["shell (zsh, bash)<br/>reads commands, starts programs"]
    Z --> T["tmux server<br/>keeps sessions alive, owns more PTYs"]
    T --> N[Neovim + gopls]
    T --> L[lazygit]
    T --> A[coding agents]
    T --> S[more shells]
    subgraph Base [Under everything]
        H["Homebrew or the distro's package manager: installs the tools"]
        ST["GNU stow: links config from the dotfiles repo"]
        M["mise: per-project tool versions and tasks"]
    end
```

Read it from top to bottom:

1. The **terminal emulator** is a normal GUI program that draws a grid of characters and turns your key presses into bytes. Any modern one works: Ghostty, WezTerm, Kitty, iTerm2 (macOS) or Windows Terminal (for WSL2). The examples use Ghostty.
2. Between the terminal and the shell sits a **PTY**, a pseudo terminal inside the kernel. The bytes between the terminal and the shell travel through it.
3. The **shell** reads what you type and starts programs. The examples use zsh. zsh is the default shell on macOS; bash is the default on most Linux distributions, including Ubuntu on WSL2. The ideas are the same in both, and the pages name the bash equivalent where it matters.
4. **tmux** is a server that keeps your sessions alive. Each pane inside it is one more PTY with one more program.
5. Inside tmux you run **Neovim**, **lazygit**, coding agents and more shells.
6. Underneath, a **package manager** installs the tools: Homebrew on macOS and Linux, or your distribution's own (`apt`, `dnf`, `pacman`). **stow** links the config files from the dotfiles repository into `~/.config`, and **mise** picks the right tool version per project.

## Reading order

Each page builds on the one before it.

| #   | Page                                           | You will learn                                                                                       |
| --- | ---------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| 1   | [Terminal and shell](terminal-and-shell.md)    | Terminal vs shell vs PTY, escape sequences, `TERM`, OSC 52, zsh startup files, `PATH`, completion    |
| 2   | [tmux](tmux.md)                                | Client and server, key tables, options and formats, `escape-time`, scripting tmux, an example config |
| 3   | [Neovim](neovim.md)                            | Modal editing as a language, registers, LazyVim and lazy.nvim, LSP, Treesitter, the Go workflow      |
| 4   | [mise](mise.md)                                | Per-project tools, `activate` vs shims vs `exec`, trust, backends, tasks, and a real misconfig       |
| 5   | [Dotfiles and everyday CLI tools](dotfiles.md) | stow link farms, Brewfiles, XDG, private overlays, and rg, fd, fzf, bat, delta, zoxide and friends   |

## How each page works

The same shape as the [Fundamentals](../fundamentals/index.md):

- **Why care?** A real problem first.
- **The idea.** Plain words and a picture.
- **Under the hood.** How the tool really works. Take your time here.
- **Try it.** Commands you can run. All output in this chapter comes from real runs on Linux (tmux 3.8, Neovim 0.12.6, mise 2026.11.14). Where macOS shows something different, the page says so.
- **Traps.** Mistakes that real setups make, many of them found in the example setup.
- **Check yourself.** A few questions. Answers are hidden; try first.

!!! tip "Experiment without breaking your setup"

    Every tool here has a way to run a throwaway copy: `tmux -L sandbox` starts a separate tmux
    server, `nvim --clean` starts Neovim without your config, `zsh -f` starts zsh without startup
    files, and `mise exec` runs one command with a tool version without changing your shell.
    Use them to test changes, including changes that may break things.
