# env-keys

`env-keys` prints the non-secret values of an env file and hides the rest. It exists for agents that run behind a credential guard, a hook that denies `cat`, `grep` and interpreters on files such as `.env.local`. Booting an app for QA still needs a port, a database name or a flag from those files, and this command is the one sanctioned way to read them.

```bash
env-keys apps/backend/.env.local DB_PORT DATABASE_URL JWT_SECRET LOG_OTP_TO_CONSOLE
```

```text
DB_PORT=5432
DATABASE_URL=postgres://db.internal:5432/app_db
JWT_SECRET=<hidden>
LOG_OTP_TO_CONSOLE=true
```

With no key named, it lists every key in file order. A key the file does not define prints `<unset>`. It exits 1 when it cannot read the file and 2 on a usage error.

## What it prints

The key's name decides, and the value has to fit the shape that name promises. Anything else prints `<hidden>`. The first row that matches a key wins.

| Key | Printed when |
|---|---|
| The name contains `SECRET`, `TOKEN`, `PASS`, `PWD`, `KEY`, `CREDENTIAL`, `PRIVATE`, `AUTH`, `SIGN`, `SALT`, `CERT`, `DSN`, `COOKIE`, `SESSION`, `JWT`, `HOOK`, `LICENSE`, `SEED` or `MNEMONIC` anywhere, in any letter case | Never |
| The value is quoted across several lines, or a comment that holds `@` follows it on its line | Never |
| The value is `true`, `false`, `0`, `1`, `yes`, `no`, `on`, `off` or empty | Always |
| `PORT`, or a name that ends in `_PORT` | The value is 1 to 5 ASCII digits |
| `HOST`, `HOSTNAME`, or a name that ends in `_HOST` or `_HOSTNAME` | The value is letters, digits, dots and dashes. A value with a colon is hidden, because `user:12345` has the same shape as `host:12345` |
| `NAME`, `DB`, `DATABASE`, `ENV`, or a name that ends in `_NAME`, `_DB`, `_DATABASE` or `_ENV` | The value is letters, digits, dots, dashes and underscores, 120 characters at most |
| `URL`, `URI`, or a name that ends in `_URL` or `_URI` | The value is printable ASCII with no space and parses as a URL with a scheme, a host name or a bracketed IPv6 address, and a path of letters, digits and `. _ ~ / -`. The command prints the scheme, the host in lower case, the port and the path, and drops the user, password, query string and fragment. Any other URL is hidden whole, and so is one with `@` in its query string or fragment |

The words in the first row match anywhere in the name, so `PGPASSWORD`, `ACCESSKEY_NAME` and `KEYCLOAK_HOST` are all hidden. That hides some harmless keys. A list that matched whole words only let `ADMINPASSWORD_NAME` through.

## Lines it does not read

The command reads only the line forms that the common dotenv loaders read the same way:

- a blank line or a `#` comment;
- `KEY=value` with an optional `export`, where an unquoted value holds no quote character and no backslash;
- a value in single quotes, double quotes or backticks that closes on the same line, with nothing after the closing quote except a comment set off by a space;
- a quoted value that runs over several lines, such as a PEM block, and closes the same way.

A quoted value may hold a backslash anywhere except just before its closing quote. A line that holds a control character other than a tab, such as a carriage return in its middle or a Unicode line separator, is outside the list, because some loaders break the line there.

At the first line outside that list the command stops reading. Every key defined from that line on prints `<hidden>`, a full listing leaves those keys out, and one note on stderr names the line:

```text
env-keys: .env.local: line 14 is not a form this command reads, so every key from that line on is hidden
```

Keys defined above that line still print, unless the file defines them again below it with `=` or `:`. The usual causes are an escaped quote such as `"pa\"ss"`, an apostrophe in an unquoted value, and text glued to a closing quote. Parsers disagree on where such a value ends, so a guess could print part of a secret as another key's value.

A comment that holds `@` hides its own key and nothing else. In `DATABASE_URL=postgres://admin:2024 #rest@db.internal/app` the comment cut the password, and what is left has the shape of a host and a port.

## Install

Needs `python3` 3.8 or newer on the PATH. The command must be called by its own name, because a credential guard that matches on `python3 <path> <env-file>` denies that form.

```bash
mkdir -p ~/.local/bin
curl -fsSL https://raw.githubusercontent.com/bhagyamudgal/skills/main/tools/env-keys/env-keys -o ~/.local/bin/env-keys
chmod +x ~/.local/bin/env-keys
```

## What it does not catch

The policy reads names, not meaning. A secret stored under an allowed name, such as `ADMIN_NAME=<an API token>`, prints. So does a secret in the path of a URL, such as a bot token in `TELEGRAM_URL=https://api.example.com/bot<token>/send`. Name such keys with one of the hidden words, or keep them out of the files agents are pointed at.

It does not expand `${OTHER}` references, and it does not model a shell. A file that a shell sources and that relies on command substitution can mean something this command does not see.

## Test

```bash
python3 -m unittest tools/eval/test_env_keys.py
```
