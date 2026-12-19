# Agentic development environment

EarthPV recommends [OpenCode](https://opencode.ai/) with **Mistral 5 Nano** for agentic
work. Its OpenCode model reference is `mistral/mistral-5-nano`. The agent can prepare
pipeline runs and review artifacts, but people still make imagery, OpenStreetMap and
capacity-validation decisions.

## Reference layout

The development environment is a Linux host with the EarthPV checkout, its pixi
environments, and a GPU where training or inference runs. The reference layout is OpenCode
above three monitoring panes:

```text
+--------------------------------+
| OpenCode: Mistral 5 Nano       |
|                                |
+--------+--------+--------------+
| bmon   | nvtop  | htop         |
+--------+--------+--------------+
```

![Example of the reference layout: OpenCode above the bmon, nvtop and htop monitoring panes.](assets/figures/opencode-reference-layout.png)

| Pane | Command | What to watch |
| --- | --- | --- |
| Agent | `opencode` | The current agent session and its working directory |
| Network | `bmon` | Receive and transmit rates for imagery downloads and other network work |
| GPU | `nvtop` | GPU utilization, memory, temperature and processes; only on the GPU host |
| System | `htop` | CPU, memory, load and the processes using them |

## Install the host tools

Install the EarthPV environments as described in [Setup](reproduce.md#install), then install
`tmux`, `htop`, `bmon` and `sshfs` with your Linux distribution's package manager. Install
`nvtop` on the GPU host as well. These are host tools, not EarthPV Python dependencies.

```bash
pixi install
pixi install -e ml
pixi run -e ml gpu-check
```

Use `ml-cpu` or `ml-rocm` instead of `ml` where [Setup](reproduce.md#install) recommends it.

## OpenCode and Mistral 5 Nano

On the development host, create or edit `~/.config/opencode/opencode.jsonc`. If you already
have a configuration, merge the model setting rather than replacing existing providers or
credentials.

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "model": "mistral/mistral-5-nano"
}
```

In OpenCode, run `/connect`, choose Mistral and enter its credentials when asked. Then use
`/models` to select Mistral 5 Nano. Keep credentials in OpenCode's user configuration, never
in the repository, a tmux configuration file or documentation.

To use the model for one command without changing the default:

```bash
opencode run --model mistral/mistral-5-nano "Read CLAUDE.md and inspect the current pipeline."
```

Start the interactive agent from the EarthPV checkout:

```bash
cd /path/to/earthpv
opencode
```

The agent needs read access to the checkout and its data, and write access to the files it is
asked to change. Tell it to read `CLAUDE.md` and the relevant runbook before starting work.

## SSH to the development host

Run OpenCode and the pipeline on the host that owns the GPU and the large data files. From
your workstation, connect with SSH:

```bash
ssh <user>@<dev-host>
```

You can also define an alias in `~/.ssh/config` on the workstation:

```sshconfig
Host earthpv-dev
  HostName <dev-host>
  User <user>
```

Then use the alias:

```bash
ssh earthpv-dev
```

Use your own SSH key and account. Do not share private keys, API credentials or a live
OpenCode session.

## tmux sessions

On the development host, enable lingering once if you want the user session to survive a
logout. This is also required for the detached pipeline jobs described in
[Operational notes](reproduce.md#operational-notes).

```bash
loginctl show-user "$USER" | grep Linger
loginctl enable-linger "$USER"
```

Create a tmux session the first time:

```bash
tmux new-session -s earthpv
```

Reattach after disconnecting:

```bash
tmux attach-session -t earthpv
```

From another machine, using the SSH alias above:

```bash
ssh -t earthpv-dev 'tmux attach-session -t earthpv'
```

List sessions with `tmux ls`. Detach with <kbd>Ctrl</kbd>-<kbd>b</kbd>, then
<kbd>d</kbd>; do not kill the tmux server just to disconnect.

| Keys | Action |
| --- | --- |
| <kbd>Ctrl</kbd>-<kbd>b</kbd>, then <kbd>%</kbd> | Split the current pane vertically |
| <kbd>Ctrl</kbd>-<kbd>b</kbd>, then <kbd>"</kbd> | Split the current pane horizontally |
| <kbd>Ctrl</kbd>-<kbd>b</kbd>, then an arrow key | Change pane |
| <kbd>Ctrl</kbd>-<kbd>b</kbd>, then <kbd>d</kbd> | Detach from the session |
| <kbd>Ctrl</kbd>-<kbd>b</kbd>, then <kbd>?</kbd> | Show tmux help |

These bindings assume the default tmux prefix. Check your own `~/.tmux.conf` if they differ.

To recreate the reference layout automatically, run these commands in a login shell on the
development host, outside an existing tmux session:

```bash
tmux new-session -d -s earthpv -n agent
agent=$(tmux display-message -t earthpv:agent -p '#{pane_id}')
tmux send-keys -t "$agent" 'opencode' Enter
bottom=$(tmux split-window -v -p 35 -P -F '#{pane_id}')
middle=$(tmux split-window -h -t "$bottom" -P -F '#{pane_id}')
right=$(tmux split-window -h -t "$middle" -P -F '#{pane_id}')
tmux send-keys -t "$bottom" 'bmon' Enter
tmux send-keys -t "$middle" 'nvtop' Enter
tmux send-keys -t "$right" 'htop' Enter
tmux select-pane -t "$agent"
tmux attach-session -t earthpv
```

The commands create a new session, so check `tmux ls` first. On a host without a GPU, omit
the `nvtop` command and use that pane for a pipeline log instead.

tmux preserves the interactive agent and monitoring session across an ordinary SSH
disconnect. For multi-hour pipeline jobs, continue to use `systemd-run --user` with lingering
as described in [Operational notes](reproduce.md#operational-notes); tmux is not a substitute
for those detached jobs.

## Access files with sshfs

[sshfs](https://github.com/libfuse/sshfs) mounts a remote directory through SSH and FUSE. It
is useful for browsing or editing files on a workstation while OpenCode and the GPU jobs
remain on the development host.

On the workstation, install `sshfs` and FUSE, create a mount point, and mount the remote
checkout:

```bash
mkdir -p ~/mnt/earthpv-dev
sshfs earthpv-dev:/path/to/earthpv ~/mnt/earthpv-dev
```

Replace the alias and remote path with your own. Without an alias, use
`sshfs <user>@<dev-host>:/path/to/earthpv ~/mnt/earthpv-dev`.

To give an agent on the workstation access to the remote files, start it in the mounted
checkout. If another agent is using the original checkout, use a separate worktree instead so
that two agents do not edit the same files concurrently. Keep large datasets, composites and
pipeline outputs on the development host; sshfs is not a replacement for local storage and
can be slow for large GeoTIFF and GeoParquet workloads.

Unmount when you are finished:

```bash
fusermount -u ~/mnt/earthpv-dev
```

Share this guide and the commands with other developers, not private SSH keys, API credentials
or a live tmux session. Each person should use their own account and OpenCode configuration.
