# Safety hook

`safety-hook.py` is a Claude Code `PreToolUse` hook for the Bash tool. It reads the tool call on stdin, exits 2 with a `BLOCKED: <reason>` line on stderr when the command could do damage that is hard to undo, and exits 0 otherwise. Claude Code shows the reason to the agent, which then asks you to run the command yourself.

The hook parses the command the way a shell splits it: quotes, escapes, newlines, comments, heredocs, `$(…)`, backticks, process substitution, subshells and `cd`. Each rule then looks at the commands that would actually run, so `git commit -m "explain git rebase"` passes while `git -C . rebase main` is blocked. It also follows `bash -c`, `sh -c`, `eval`, `alias`, `trap`, `env`, `nice`, `timeout`, `xargs`, `find -exec`, `git submodule foreach`, `script`, heredocs and here-strings fed to a shell, `source <(…)`, `bash /dev/stdin`, `bash -s`, and `echo`, `printf` or `cat <<EOF` output piped into a shell. It decodes backslash escapes the way the shell does, including `\xHH` and octal, both in `$'…'` words and in `printf` or `echo -e` output, fills a `printf` format's `%s`, `%b` and `%c` with their arguments, and resolves `~user` paths.

A `cd` changes the directory the later commands are checked in, but only where bash would carry it over. A `cd` in a pipeline, in a `( … )` group, or in an `&&`/`||` list that ends with `&` stays there. A `cd` that might fail, such as `cd build; rm -rf *`, leaves both directories possible, so the hook checks the later commands in each. `cd build && rm -rf *` and `cd build || exit; rm -rf *` are checked in `build` only. An `exit` that also redirects output does not count as an exit, because the redirect can fail first. After a `cd` the hook cannot follow, such as `cd -`, `popd`, `eval cd` or `cd "$DIR"`, an `rm -r` of a relative path blocks, and so does a relative write whose path has a part starting with a dot, such as `.bashrc` or `../.ssh/config`, or that names a credential file such as `authorized_keys`, `known_hosts`, `id_rsa`, `*.pem`, `*.key` or `credentials`. Other relative writes, such as `> build.log`, pass.

It fails closed. Malformed input, a command it cannot parse (except a stray `)`, which bash refuses to run past anyway), or any internal error blocks the command. So does a command that leaves more than eight possible working directories, needs more than 40,000 command checks or reads more than four times its own length in all (counting each nested `$(…)` and each possible directory), or wraps a command in more than 31 `env`, `nice`, `timeout` or similar wrappers. One case fails open: if the hook runs past its timeout, Claude Code lets the command through. A command of 65,536 characters, the longest it accepts, takes under a second.

It is a guardrail against agent mistakes, not a sandbox. Code that builds a command at runtime gets past it. Examples are `python -c`, `node -e`, a script file, `curl … | bash`, and commands run inside a container through `docker exec` or `docker run`. The one container check is destructive SQL sent to a database client.

### Variables

The hook replaces a variable with its value when the same command assigns it once, to plain text, at a point that certainly ran. `S=/tmp/x; rm -rf $S/base` is checked as `rm -rf /tmp/x/base`, so it passes, and `S=/home/me; rm -rf $S` blocks. An assignment after `&&` counts until that `&&` chain ends, so `cd a && S=/tmp/x; rm -rf $S/home` still blocks, because a failed `cd` would leave `$S` empty.

It does not trust an assignment:

- inside `if`, a loop, a function, `( … )`, a pipeline or a background job, after `||`, or on a line with a redirect
- inside `bash -c`, `trap` or a heredoc fed to a shell, because in `bash -c "S=/tmp/x; rm -rf $S/home"` the outer shell empties `$S` first
- of a name that `read`, `unset`, `for`, `local`, `printf -v` or a similar command also uses, or that arithmetic such as `(( S++ ))` updates

It trusts no variable at all when the command uses `source`, `eval`, `alias` or `coproc`, changes `IFS`, sets a `trap` for any signal other than `EXIT`, or sets a variable whose name is only known at runtime, such as `unset $n`, `$cmd S` or `{unset,echo} S`. It also leaves a command alone when that command holds a literal dollar sign, as in `cd '$S'`.

`d=$(mktemp -d); rm -rf $d` passes for exactly `$d`, while `rm -rf $d/x` and `rm -rf "$d"/*` block, because `mktemp` can fail and leave `$d` empty.

## Install

Needs `python3` 3.8 or newer on the PATH.

```bash
mkdir -p ~/.claude
curl -fsSL https://raw.githubusercontent.com/bhagyamudgal/skills/main/tools/safety-hook/safety-hook.py -o ~/.claude/safety-hook.py
```

Then register it in `~/.claude/settings.json`, merged into any `hooks` you already have:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [{ "type": "command", "command": "python3 -I \"$HOME/.claude/safety-hook.py\" || exit 2" }]
      }
    ]
  }
}
```

Claude Code treats any exit code other than 2 as a non-blocking hook error. The `|| exit 2` turns a missing `python3` (exit 127) into a block instead of an allow. `-I` stops Python from importing modules from the working directory.

### Protecting your own directories

The hook always protects `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, `~/.docker` and `~/.config/gh`. Inside `~/.claude` it protects only the files that change what the agent may do: `settings.json`, `settings.local.json`, `hooks/`, `plugins/`, `.credentials.json` and `safety-hook.py` itself. Path checks against these protected paths ignore case, since the default macOS filesystem does. Memory files, skills, plans and session logs under `~/.claude` stay writable, because agents update them as routine work. To protect more, set `SAFETY_HOOK_PROTECTED_DIRS` to a colon-separated list. `~/` expands to your home, and a relative entry is read relative to your home:

```json
{
  "env": { "SAFETY_HOOK_PROTECTED_DIRS": "~/.my-tool:~/.config/other-tool" }
}
```

## What it blocks

| Area | Blocked | Still allowed |
|---|---|---|
| git | `reset --hard` and `push --mirror`, also abbreviated down to `--h` and `--m`, `rebase`, `cherry-pick`, `push --force`, `push -f` and combined flags such as `-fu`, `push +ref`, with or without `-C`/`-c` before the subcommand, and global `-c`/`--config-env` settings or `GIT_CONFIG_KEY_*`/`GIT_CONFIG_PARAMETERS` variables for keys that run a command or hide the subcommand: `alias.*`, `core.pager`, `core.editor`, `core.sshCommand`, `core.fsmonitor`, `core.hooksPath`, `core.askPass`, `core.gitProxy`, `core.alternateRefsCommand`, `pager.*`, `sequence.editor`, `credential.*`, `filter.*`, `include.*`, `includeIf.*`, `diff.external`, `diff.*.command`, `merge.*.driver`, `difftool.*`, `mergetool.*`, `gpg.program`, `gpg.*.program`, `ssh.variant`, `uploadpack.*`, `remote.*.uploadpack`/`receivepack`/`vcs`, `*.textconv`, `protocol.allow` and `protocol.ext.allow`, also as `clone -c`/`--config`, and `remote.*.mirror` set to true; the variables `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_PAGER`, `GIT_EDITOR`, `GIT_SEQUENCE_EDITOR`, `GIT_ASKPASS`, `GIT_EXTERNAL_DIFF`, `GIT_PROXY_COMMAND`, `GIT_ALLOW_PROTOCOL`, `GIT_CONFIG`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `GIT_EXEC_PATH` and `GIT_TEMPLATE_DIR` unless empty or `/dev/null`, `PAGER`, `LESSOPEN` and `LESSCLOSE`, set with `=` or `+=` and whether set before `git`, through `env`, by `export` or `declare`, or on a line of their own; and `--upload-pack`, `--receive-pack`, `--exec` (also abbreviated down to `--u` and `--e`) and `clone -u`, also inside a flag bundle such as `-qu`, on `clone`, `fetch`, `pull`, `push`, `ls-remote` and `archive` | `git -c core.pager=cat log`, `git -c credential.helper= push` and other settings of those keys to an empty, boolean, `never`, `cat`, `less` or `more` value, or bare `less`/`more` with display flags such as `less -FRX` (not a path such as `/tmp/x/less`, and not `-o`, `-k` or `+cmd`); `/dev/null`, as in `GIT_CONFIG_GLOBAL=/dev/null`; `protocol.version`, `protocol.file.allow` and `url.*.insteadOf`; `-c` after the subcommand, as in `git grep -c`; `push --force-with-lease`, which aborts when the remote moved since your last fetch; any text inside a commit message or PR body, including `GIT_SSH_COMMAND=` written there; `git diff --ext-diff` |
| `rm`, `unlink`, `shred`, `find -delete` | `/`, your home itself, `/tmp` itself, system roots (`/etc`, `/usr`, `/var`, `/opt`, `/dev`, other users' homes, and on macOS `/System`, `/Library`, `/Applications`, `/private`), the protected directories above, globs that reach into any of those or whose pattern can match one, `rm -r` or `find -delete` on a directory that holds a protected directory, brace expansion, a recursive target built from command substitution or from a variable other than `$HOME`/`$PWD`, unless the hook can tell its value (see [Variables](#variables)), a single-file target built that way that has a `..` part, a brace, or literal text that can land in one of the paths above or directly in a system root or your home, such as `rm ~/.ssh/$KEY`, `rm ~/.claude/$F` or `rm $X/home/me/.ssh/id_rsa`, also after substituting a value the same command assigns with `NAME=` or loops over with `for NAME in`, `rm -r` outside the working directory and temp dirs, `rm -r *` or `rm -r .*` on the working directory itself, the same through `find -exec rm -r {}` or `find -delete` with no narrowing test such as `-name`, `-type`, `-path` or `-mtime` (`-mindepth`, `-maxdepth`, `-prune`, `-true`, `-readable` and unknown tests do not count, and an `-o` counts only when every branch has a narrowing test and no action comes before it), `rm -r` through `xargs`, and `rm -r` after a relative `cd` while `CDPATH` is set | single files anywhere else under your home; a single file whose path the shell fills in at runtime, such as `rm "$snapshot_index"` or `rm -f "$S/base"`; `rm -r` inside the working directory (after any `cd`), `/tmp`, `/var/tmp`, `/private/tmp` and `/var/folders`; globs with a literal part such as `rm -rf *.log` or `rm -rf dist/*`; `find . … -delete` with a filter inside the working directory |
| Writes | redirects (`>`, `>>`, `&>`), `tee`, `cp`, `mv`, `ln`, `install`, `rsync`, `dd of=`, `truncate`, `sed -i`, `perl -i`, `curl -o`/`--output-dir`, `wget -O`/`-P`, `tar -x … -C`, `tar -c`/`-r`/`-u -f` (also the dashless `tar cf` and `tar cbf 20 x.tar`) and `unzip -d` into a protected path, into a directory that holds one (such as `cp x ~/.claude/` or `cp x ~/.config/`), or into a shell config file (`.bashrc`, `.zshrc`, `.profile`, `.bash_profile`, `.zprofile`, `.zshenv`, `.zlogin`, `.bash_login`, anything under `~/.config/fish`); `tar -x … -C` and `unzip -d` into `/` or your home itself | reading those files; writes to `/dev/null`, `/dev/stdout`, `/dev/stderr`; `tar -c -C ~/.ssh` and `tar -tf`, which only read; `wget -P ~` and `curl --output-dir ~` |
| `sudo` | everything except the three forms on the right, plus all of `doas`, `su`, `pkexec` and `run0` | `sudo -n true`, `sudo apt-get update`, `sudo apt-get install -y <package names>` (no `.deb` paths, no `-o` options) |
| Services and power | `systemctl` verbs that change a system unit, `systemctl -H`/`-M`, any `service` call other than `service <name> status` and `service --status-all`, `launchctl load`/`unload`/`bootstrap`/`bootout`/`kickstart`/`enable`/`disable`/`remove`/`submit`/`kill`/`stop`/`start`, `defaults write`, `scutil --set`, `networksetup` changes, `shutdown`, `reboot`, `halt`, `poweroff`, `init <runlevel>` and `telinit <runlevel>` | read-only `systemctl` verbs, any `systemctl --user` command, `launchctl list`, a project script named `./init` |
| Databases | `DROP DATABASE`/`SCHEMA`/`TABLE`, `TRUNCATE`, `DELETE FROM x` without a real `WHERE` (a `where` inside quotes does not count), `EXECUTE 'DROP …'`, `dropDatabase()`, `.drop()`, `deleteMany({})` and `FLUSHALL`/`FLUSHDB`, in any case and after SQL comments, when they reach a client such as `psql`, `mysql`, `sqlite3`, `mongosh` or `redis-cli` through arguments (including `--command=`), a heredoc or a pipe, including text that `printf`, `echo -e` or a `$(…)` decodes from escapes, and through `docker exec` and a `sh -c` or heredoc-fed shell inside it, and after a psql meta-command line such as `\c db`; `dropdb`; `mysqladmin drop` | the same words anywhere a client does not receive them, or inside a comment after a harmless statement |
| Docker | `system`/`container`/`image`/`volume`/`network`/`builder` `prune`, `volume rm`, `network rm`, forced `rm`/`rmi` (also as `container rm`/`image rm`), `stop`/`kill`/`rm` on `$(…)` or `--all`, `compose down -v` | everything else, including `docker rm <name>` |
| Other | global `npm`/`yarn`/`pnpm`/`bun` uninstall, firewall tools (`iptables`, `nft`, `ufw`, `firewall-cmd`, `pfctl`), `kill` of PID 1 or `-1`, `killall`/`pkill` of `init`/`systemd`/`launchd`, `mkfs*`, `fdisk`, `sfdisk`, `gdisk`, `sgdisk`, `parted`, `wipefs`, `blkdiscard`, `diskutil`, `chmod`/`chown`/`chgrp` on a protected path, or with `-R` on a directory that holds one, any `crontab` call other than listing, fork bombs, a `while true` loop that starts background jobs, `curl`/`wget`/`nc`/`scp`/`rsync` in the same pipeline as a secret file (`.env`, `*.env`, SSH keys, `.pem`, `.key`, `.netrc`, `.npmrc`, `.pgpass`, `credentials`, the directories `.ssh`, `.aws`, `.gnupg`, `.kube`, `.docker`, `.config/gh` and anything under them) | `crontab -l`, `crontab -u <user> -l`, local `chmod +x` |

Not covered: `git clean`, `git push --delete`, `UPDATE` without `WHERE`, `DROP INDEX` and `DROP VIEW`, a `WHERE` that is always true other than `1=1` and `true` or that sits inside a PostgreSQL `$$` string, a `find` test that matches everything other than `-name '*'`, such as `-path './*'` or `-regex '.*'`, SQL built at runtime such as `EXECUTE format('DROP TABLE %I', t)` or `EXECUTE 'DROP ' || 'TABLE t'`, a command that `EDITOR` or `VISUAL` names for `git commit`, git or `less` reading a config or key file the agent wrote earlier through `HOME`, `XDG_CONFIG_HOME`, `GIT_DIR` or `LESSKEY`, `git bisect run` and `tar --checkpoint-action=exec`, a glob in a redirect target such as `>> ~/.bashr?`, output piped into a shell or database client from a `{ … }` group or a compound command such as `if` or `while`, the contents of `psql -f <file>` and `sqlite3 .read`, non-recursive `xargs rm`, and a destructive command staged across several tool calls (written to a file in one, run in the next). Values the hook cannot know before the command runs are let through rather than blocked, so routine commands keep working: a command name built from a variable (`$EDITOR file`), a write target built from one (`> "$LOG_FILE"`) unless the same command assigns it, a path that reaches a protected directory through a symlink, `HOME` reassigned inside the command, and a single-file `rm` of a variable whose value comes from outside the command or from `$(…)`, such as `find … | while read f; do rm "$f"; done`.

## Test

```bash
python3 -m unittest tools/eval/test_safety_hook.py
```

Each case runs the hook with `HOME=/home/user` and a working directory of `/home/user/project`. Add a blocked and an allowed case for every rule you change. CI runs the suite on Linux only. The hook uses only the Python standard library and no shell tools, so it behaves the same on macOS.
