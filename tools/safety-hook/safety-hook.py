#!/usr/bin/env python3
import collections
import itertools
import json
import os
import re
import sys

BLOCK_EXIT = 2
ALLOW_EXIT = 0
MAX_NESTING = 8
MAX_COMMAND_LENGTH = 64 * 1024
MAX_PATH_LENGTH = 4096
FUNCTION_BODY_WINDOW = 256
MAX_WRAPPERS = 32
MAX_DIRECTORY_CANDIDATES = 8
MAX_BOUND_WORDS = 64
MAX_BINDING_DEPTH = 4
MAX_TRACKED_VALUE_LENGTH = 512
MAX_SEGMENT_ANALYSES = 40_000
MAX_PARSED_CHARACTERS = 4 * MAX_COMMAND_LENGTH
EXTRA_PROTECTED_VARIABLE = "SAFETY_HOOK_PROTECTED_DIRS"

HOME = os.path.normpath(os.path.expanduser("~"))
SYSTEM_ROOTS = (
    "/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/proc", "/root",
    "/run", "/sbin", "/snap", "/srv", "/sys", "/usr", "/var", "/home", "/mnt", "/media", "/nix",
    "/Users", "/System", "/Library", "/Applications", "/private", "/Volumes", "/cores", "/Network",
)
SCRATCH_ROOTS = ("/tmp", "/var/tmp", "/private/tmp", "/var/folders", "/private/var/folders")
DEFAULT_PROTECTED_HOME_PATHS = (
    ".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config/gh", ".claude/settings.json",
    ".claude/settings.local.json", ".claude/hooks", ".claude/plugins", ".claude/.credentials.json",
    ".claude/safety-hook.py",
)
DEVICE_SINKS = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/zero")
SHELL_RC_FILES = {
    ".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc", ".zprofile", ".zshenv", ".zlogin",
}
FISH_CONFIG_DIR = ".config/fish"
RESERVED_WORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}"}
COMPOUND_WORDS = RESERVED_WORDS | {"for", "case", "select", "function"}
UNTRACKED_VARIABLES = {
    "HOME", "PWD", "OLDPWD", "IFS", "_", "GROUPS", "FUNCNAME", "DIRSTACK", "RANDOM", "SECONDS", "LINENO",
    "UID", "EUID", "PPID", "REPLY", "MAPFILE", "OPTARG", "OPTIND", "COPROC", "BASH_REMATCH",
}
UNTRACEABLE_PROGRAMS = {".", "source", "eval", "alias", "coproc", "vared", "zparseopts", "repeat", "strftime"}
REASSIGNING_PROGRAMS = {"unset", "read", "mapfile", "readarray", "let", "getopts", "local", "declare", "typeset", "readonly", "sysread"}
PROGRAM_PREFIXES = RESERVED_WORDS | {"builtin", "command", "time", "noglob", "nocorrect", "-p", "--", "-"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
SHELL_VALUE_OPTIONS = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
DB_CLIENTS = {
    "psql", "pgcli", "mysql", "mariadb", "mycli", "sqlite3", "litecli", "duckdb", "usql", "cockroach",
    "clickhouse", "clickhouse-client", "cqlsh", "mongo", "mongosh", "sqlcmd", "redis-cli",
}
CONTAINER_TOOLS = {"docker", "podman", "docker-compose", "kubectl"}
NETWORK_TOOLS = {"curl", "wget", "nc", "ncat", "netcat", "socat", "scp", "sftp", "ftp", "rsync", "http", "https", "xh"}
FIREWALL_TOOLS = {"iptables", "ip6tables", "nft", "ufw", "firewall-cmd", "pfctl"}
ESCALATION_TOOLS = {"doas", "su", "pkexec", "run0", "runuser"}
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
GIT_RECOVERY_OPTIONS = {"--abort", "--quit", "--continue", "--skip"}
PACKAGE_MANAGERS = {"npm", "yarn", "pnpm", "bun"}
UNINSTALL_VERBS = {"uninstall", "un", "unlink", "remove", "rm", "r"}
SYSTEMCTL_READ_VERBS = {
    "status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers",
    "list-sockets", "list-dependencies", "show", "cat", "help",
}
SYSTEMCTL_VALUE_OPTIONS = {"-t", "--type", "-p", "--property", "--state", "-n", "--lines", "-o", "--output"}
LAUNCHCTL_CHANGE_VERBS = {
    "load", "unload", "enable", "disable", "bootstrap", "bootout", "kickstart", "remove", "submit", "kill", "stop", "start",
}
DISK_TOOLS = {"dropdb", "fdisk", "parted", "diskutil", "sfdisk", "wipefs", "sgdisk", "gdisk", "blkdiscard"}
POWER_TOOLS = {"shutdown", "reboot", "halt", "poweroff"}
DOWNLOAD_OUTPUTS = {
    "curl": ("o", ("--output",), "", ("--output-dir",)),
    "wget": ("O", ("--output-document",), "P", ("--directory-prefix",)),
    "tar": ("", (), "C", ("--directory",)),
    "unzip": ("", (), "d", ()),
}
NETWORKSETUP_READ_PREFIXES = ("-get", "-list", "-print", "-help", "-version", "-show")
APT_FLAGS = {"-y", "--yes", "-q", "-qq", "--quiet", "--no-install-recommends"}
APT_PACKAGE = re.compile(r"^[a-z0-9][a-z0-9.+-]*(:[a-z0-9-]+)?(=[A-Za-z0-9.+:~-]+)?$")
SUDO_FLAG = re.compile(r"^-[nS]+$")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
CHMOD_MODE = re.compile(r"^([0-7]{3,4}|[ugoa]*[-+=][rwxXstugo]*(,[ugoa]*[-+=][rwxXstugo]*)*)$")
ASSIGNED_VALUE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
WHOLE_REFERENCE = re.compile(r"^\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))$")
PLAIN_REFERENCE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_\[:]))")
LITERAL_VALUE = re.compile(r"^[^\s$`*?\[\]{}\\;|&<>()]+$")
FRESH_DIRECTORY = re.compile(r"^\$\(\s*mktemp(?:\s+(?:\"[^\"\s`(]*\"|'[^'\s]*'|[^\s\"'\\;|&()`<>]+))*\s*\)$")
SCRIPT_CHARACTERS = re.compile(r"[\s;|&<>()]")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ASSIGNED_NAME = re.compile(r"(?<![A-Za-z0-9_$])([A-Za-z_][A-Za-z0-9_]*)(?:\[|\+?=|::=)")
PLAINLY_ASSIGNED_NAME = re.compile(r"(?:^|(?<=[\s;&|(]))([A-Za-z_][A-Za-z0-9_]*)=")
ARITHMETIC_UPDATE = re.compile(r"\+\+|--|<<=|>>=|(?<![=!<>])=(?!=)")
ARITHMETIC_NAME = re.compile(r"(?<![A-Za-z0-9_$])[A-Za-z_][A-Za-z0-9_]*")
BRACED_PROGRAM = re.compile(r"(?:[A-Za-z0-9_{},-]|(?<=[{,])\.(?=[,}]))+")
RUNTIME_OPTION = re.compile(r"-[A-Za-z]*[$`{]|`|\$\(|[${][^\s\\%\"]*$")
SPLIT_REFERENCE = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*[\"'\\]+[A-Za-z0-9_]")
DESCRIPTOR_NAME = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}[<>]")
ATTACHED_NAME = {"read": re.compile(r"^-[ers]*a(.+)"), "printf": re.compile(r"^-v(.+)")}
MKTEMP_WITHOUT_DIRECTORY = re.compile(r"^(?:-[a-z]*u|--(?:dry|help|version))")
HEREDOC_ESCAPE = re.compile(r"\\([$`\\]|\n)")
VARIABLE_REFERENCE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
PARAMETER_FALLBACK = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:?[-=+?]([^}]*)\}")
BRACE_EXPANSION = re.compile(r"\{[^{}]*(,|\.\.)[^{}]*\}")
SQL_DESTRUCTIVE_STATEMENT = re.compile(
    r"(?:^|\b(?:begin|then|else|loop|do)\s+|\bexecute\s+(?:E?'\s*|\$\w*\$\s*)?)(?:drop\s+(?:database|schema|table|owned)\b|truncate\b)",
    re.IGNORECASE | re.MULTILINE,
)
SQL_DELETE = re.compile(r"\bdelete\s+from\b", re.IGNORECASE)
SQL_REAL_WHERE = re.compile(r"\bwhere\b(?!\s+(?:1\s*=\s*1|true)\b)", re.IGNORECASE)
SQL_QUOTED = re.compile(r"(?<!\w)[eE]'(?:[^'\\]|\\.|'')*'|'[^']*(?:''[^']*)*'|\"[^\"]*\"|`[^`]*`")
DATASTORE_WIPE = re.compile(
    r"\bdropDatabase\s*\(|\bflush(?:all|db)\b|\.drop\s*\(\s*\)|\bdeleteMany\s*\(\s*\{\s*\}\s*\)", re.IGNORECASE
)
SECRET_FILE = re.compile(
    r"(^|[\s/'\"=@<:])([\w-]*\.env(\.[\w-]+)*|(\.ssh|\.aws|\.gnupg|\.kube|\.docker|\.config/gh)(/[\w./-]*)?|id_(rsa|ed25519|ecdsa|dsa)|[\w.-]*\.pem|[\w.-]*\.key|\.netrc|\.npmrc"
    r"|\.pgpass|\.git-credentials|credentials(\.json)?)(?=$|[\s'\")`;|&*?\[])",
    re.IGNORECASE,
)
FUNCTION_DEFINITION = re.compile(
    r"(?:\bfunction\s+([^\s;&|(){}]{1,64})|(?<![^\s;&|(){}])([^\s;&|(){}]{1,64})\s*\(\))\s*(?:\(\))?\s*\{"
)
WHILE_TRUE = re.compile(r"\bwhile\s+(?:true|:)\s*;?\s*do\b")
LOOP_KEYWORD = re.compile(r"(?:^|[;\n&|({])\s*(done|do)(?![\w-])")
QUOTE_OR_COMMENT = re.compile(
    r"\\.|\$'(?:[^'\\]|\\.)*'|'[^']*'|\"(?:[^\"\\]|\\.)*\"|(?:^|(?<=\s))#[^\n]*", re.MULTILINE
)
BACKGROUND_AMPERSAND = re.compile(r"(?<![&<>|])&(?![&>])")
TRAILING_AMPERSAND = re.compile(r"\s*&(?![&>])")
ECHO_FLAGS = re.compile(r"^-[neE]+$")
PRINTF_DIRECTIVE = re.compile(r"%(?:%|[-+ #0]*(\*|[1-9][0-9]*)?(?:\.(\*|[0-9]*))?([a-zA-Z]))")
SHELL_ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|c.|[0-7]{1,3}|.)", re.DOTALL)
ECHO_ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|c.|0[0-7]{0,3}|.)", re.DOTALL)
ESCAPED_CHARACTERS = {
    "n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b", "E": "\x1b", "\\": "\\",
    "'": "'", '"': '"', "?": "?",
}
GIT_COMMAND_CONFIG = re.compile(
    r"^(?:alias\.|core\.(?:fsmonitor|sshcommand|pager|editor|hookspath|askpass|gitproxy|alternaterefscommand)"
    r"|sequence\.editor|pager\.|diff\.external|diff\.[^.]+\.(?:command|textconv)|merge\.[^.]+\.driver|credential\."
    r"|filter\.|gpg\.(?:[\w-]+\.)?program|ssh\.variant|uploadpack\.|include(?:if)?\.|(?:diff|merge)tool\."
    r"|remote\.[^.]+\.(?:uploadpack|receivepack|vcs)|[\w.-]*\.textconv|protocol\.(?:ext\.)?allow$)",
    re.IGNORECASE,
)
GIT_HARMLESS_CONFIG_VALUES = {
    "", "cat", "less", "more", "true", "false", ":", "0", "1", "yes", "no", "on", "off", "never", "/dev/null",
}
GIT_SAFE_PAGERS = {"cat", "less", "more"}
GIT_PAGER_FLAG = re.compile(r"^-[FRSXKimMNQ]+$")
SHELL_METACHARACTERS = re.compile(r"[;&|$`<>(){}\\'\"\n*?\[]")
GIT_CONFIG_ENVIRONMENT = re.compile(r"^GIT_CONFIG_(?:PARAMETERS|KEY_\d+)\+?=")
GIT_COMMAND_ENVIRONMENT = re.compile(
    r"^(?:GIT_(?:SSH_COMMAND|SSH|PAGER|EDITOR|SEQUENCE_EDITOR|ASKPASS|EXTERNAL_DIFF|PROXY_COMMAND|ALLOW_PROTOCOL)"
    r"|PAGER|LESSOPEN|LESSCLOSE)\+?=(.*)$",
    re.DOTALL
)
GIT_PATH_ENVIRONMENT = re.compile(
    r"^GIT_(?:CONFIG|CONFIG_GLOBAL|CONFIG_SYSTEM|EXEC_PATH|TEMPLATE_DIR)\+?=(.*)$", re.DOTALL
)
GIT_SAFE_PATH_VALUES = {"", "/dev/null"}
CREDENTIAL_FILE_NAMES = {"authorized_keys", "authorized_keys2", "known_hosts"}
GIT_COMMAND_OPTIONS = ("--upload-pack", "--receive-pack", "--exec")
GIT_MIRROR_CONFIG = re.compile(r"^remote\.[^.]+\.mirror$", re.IGNORECASE)
GIT_FALSE_VALUES = {"false", "0", "no", "off"}
EXPORT_COMMANDS = {"export", "declare", "typeset", "local", "readonly"}
TAR_WRITE_MODES = set("cruA")
TAR_WRITE_OPTIONS = {"--create", "--append", "--update", "--concatenate", "--catenate"}
SQL_RETURNING = re.compile(r"\breturning\b", re.IGNORECASE)
GIT_COMMAND_OPTION_SHORTEST = 3
GIT_TRANSPORT_SUBCOMMANDS = {"clone", "fetch", "pull", "push", "ls-remote", "archive"}
TAR_VALUE_LETTERS = set("bfgCHKLNTVX")
EVAL_DIRECTORY_CHANGE = re.compile(r"(?<![\w-])(?:cd|pushd|popd)(?![\w-])")
MAX_CODE_POINT = 0x10FFFF
CONTROL_CHARACTER_MASK = 0x1F
RUNLEVEL = re.compile(r"^[0-6sSqQ]$")
INIT_COMMANDS = {"init", "telinit", "/sbin/init", "/usr/sbin/init", "/sbin/telinit", "/usr/sbin/telinit"}
FIND_FILTERS = {
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex", "-type", "-xtype", "-size",
    "-empty", "-perm", "-user", "-group", "-uid", "-gid", "-nouser", "-nogroup", "-links", "-inum", "-samefile",
    "-lname", "-ilname", "-mtime", "-mmin", "-atime", "-amin", "-ctime", "-cmin", "-used", "-fstype", "-context",
}
FIND_ALTERNATIVES = {"-o", "-or", ","}
FIND_NAME_TESTS = {"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename"}
FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir", "-delete"}
SCRIPT_VALUE_OPTIONS = (
    "-t", "-T", "-B", "-I", "-O", "-E", "-m", "-F", "--log-out", "--log-in", "--log-io", "--log-timing", "--timing",
    "--logging-format", "--output-limit", "--echo",
)
FLOCK_VALUE_OPTIONS = ("-w", "--wait", "--timeout", "-E", "--conflict-exit-code")
ARCHIVE_TOOLS = {"tar", "unzip"}
STDIN_SOURCES = ("/dev/stdin", "-")
OPERATORS = (
    "&>>", "<<<", "<<-", ";;&", ";;", "&&", "||", "|&", ">>", ">|", ">&", "<&", "<>", "&>", "<<", ";&",
    "|", "&", ";", "(", ")", "<", ">",
)
WRITE_REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>"}
EXIT_COMMANDS = {"exit"}
PIPE_TERMINATORS = ("|", "|&")
AND_OR_JOINERS = {"&&", "||", *PIPE_TERMINATORS}


class Blocked(Exception):
    pass


class ParseError(Exception):
    pass


class Segment:
    def __init__(self, pipeline, stream, depth, reset_from):
        self.words = []
        self.pipeline = pipeline
        self.stream = stream
        self.depth = depth
        self.reset_from = reset_from
        self.terminator = None
        self.write_targets = []
        self.is_redirected = False
        self.has_literal_dollar = False
        self.input_texts = []
        self.nested_texts = []

    def has_content(self):
        return bool(self.words or self.write_targets or self.input_texts or self.nested_texts)


class Call:
    def __init__(
        self, cwd, protected_dirs, working_dir, nesting, segment, from_stdin=False, placeholders=None,
        is_cdpath_set=False, budget=None, command_text="", fresh_names=frozenset(),
    ):
        self.cwd = cwd
        self.command_text = command_text
        self.budget = budget
        self.fresh_names = fresh_names
        self.is_cdpath_set = is_cdpath_set
        self.protected_dirs = protected_dirs
        self.working_dir = working_dir
        self.nesting = nesting
        self.segment = segment
        self.from_stdin = from_stdin
        self.placeholders = placeholders

    def derive(self, **changes):
        values = dict(self.__dict__)
        values.update(changes)
        return Call(**values)


def find_closing(text, start, opener, closer):
    depth = 1
    index = start
    quote = None
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "\\":
            index += 2
            continue
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise ParseError(f"unclosed {opener}")


def find_backtick(text, start):
    index = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "`":
            return index
        index += 1
    raise ParseError("unclosed backtick")


def extract_substitutions(text):
    found = []
    index = 0
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text.startswith("$(", index) and not text.startswith("$((", index):
            end = find_closing(text, index + 2, "(", ")")
            found.append(text[index + 2:end])
            index = end
        elif text[index] == "`":
            end = find_backtick(text, index + 1)
            found.append(text[index + 1:end])
            index = end
        index += 1
    return found


class CommandParser:
    def __init__(self, text):
        self.text = text
        self.index = 0
        self.depth = 0
        self.pipeline = 0
        self.stream = 0
        self.opened = None
        self.segments = []
        self.segment = self.start_segment()
        self.word = None
        self.is_word_quoted = False
        self.redirect = None
        self.heredocs = []

    def start_segment(self, carried=None):
        reset_from = min((depth for depth in (carried, self.opened) if depth is not None), default=None)
        self.opened = None
        segment = Segment(self.pipeline, self.stream, self.depth, reset_from)
        self.segments.append(segment)
        return segment

    def append(self, chars):
        if self.word is None:
            self.word = []
        self.word.append(chars)

    def append_literal(self, chars):
        self.segment.has_literal_dollar |= "$" in chars
        self.append(chars)

    def current_word(self):
        return None if self.word is None else "".join(self.word)

    def finish_word(self):
        if self.word is None:
            return
        word, is_quoted = self.current_word(), self.is_word_quoted
        self.word, self.is_word_quoted = None, False
        kind, self.redirect = self.redirect, None
        self.segment.is_redirected = self.segment.is_redirected or kind is not None
        if kind is None:
            self.segment.words.append(word)
        elif kind == "write" or (kind == "duplicate" and not (word.isdigit() or word == "-")):
            self.segment.write_targets.append(word)
        elif kind in ("heredoc", "heredoc-strip"):
            self.heredocs.append((word, kind == "heredoc-strip", is_quoted, self.segment))
        elif kind == "herestring":
            self.segment.input_texts.append(word)

    def is_line_continued(self):
        is_empty = self.word is None and self.redirect is None and not self.segment.has_content()
        return is_empty and len(self.segments) > 1 and self.segments[-2].terminator in AND_OR_JOINERS

    def split(self, terminator=";"):
        self.finish_word()
        if self.redirect is not None:
            raise ParseError("redirect without a target")
        self.segment.terminator = terminator
        if terminator in ("&", *PIPE_TERMINATORS) and not self.segment.has_content() and len(self.segments) > 1:
            self.segments[-2].terminator = terminator
        if terminator not in PIPE_TERMINATORS:
            self.pipeline += 1
        if terminator not in (*PIPE_TERMINATORS, "(", ")") and self.depth == 0:
            self.stream += 1
        self.segment = self.start_segment(None if self.segment.has_content() else self.segment.reset_from)

    def parse(self):
        while self.index < len(self.text):
            self.step(self.text[self.index])
        self.split()
        if self.heredocs:
            self.read_heredocs()
        return [segment for segment in self.segments if segment.has_content()]

    def step(self, char):
        text = self.text
        if char in " \t\r":
            self.finish_word()
            self.index += 1
        elif char == "\n":
            if not self.is_line_continued():
                self.split()
            self.index += 1
            self.read_heredocs()
        elif char == "#" and self.word is None:
            newline = text.find("\n", self.index)
            self.index = len(text) if newline == -1 else newline
        elif char == "\\":
            self.read_escape()
        elif char == "'":
            end = text.find("'", self.index + 1)
            if end == -1:
                raise ParseError("unclosed single quote")
            self.append_literal(text[self.index + 1:end])
            self.is_word_quoted = True
            self.index = end + 1
        elif char == '"':
            self.read_double_quote()
        elif char == "`":
            end = find_backtick(text, self.index + 1)
            self.segment.nested_texts.append(text[self.index + 1:end])
            self.append(text[self.index:end + 1])
            self.index = end + 1
        elif char == "$":
            self.read_dollar()
        elif char in "<>" and text.startswith("(", self.index + 1):
            end = find_closing(text, self.index + 2, "(", ")")
            self.segment.nested_texts.append(text[self.index + 2:end])
            self.append(text[self.index:end + 1])
            self.index = end + 1
        elif text.startswith("((", self.index) and self.word is None and self.read_arithmetic_command():
            return
        elif char in "|&;()<>":
            self.read_operator()
        else:
            self.append(char)
            self.index += 1

    def read_escape(self):
        following = self.text[self.index + 1:self.index + 2]
        if following == "\n":
            self.index += 2
            return
        self.append_literal(following or "\\")
        self.is_word_quoted = True
        self.index += 2

    def read_double_quote(self):
        text = self.text
        index = self.index + 1
        buffer = []
        while index < len(text):
            char = text[index]
            if char == '"':
                self.append("".join(buffer))
                self.is_word_quoted = True
                self.index = index + 1
                return
            if char == "\\" and text[index + 1:index + 2] in ('"', "\\", "$", "`", "\n"):
                self.segment.has_literal_dollar |= text[index + 1] == "$"
                buffer.append("" if text[index + 1] == "\n" else text[index + 1])
                index += 2
            elif text.startswith("$(", index) and not text.startswith("$((", index):
                end = find_closing(text, index + 2, "(", ")")
                self.segment.nested_texts.append(text[index + 2:end])
                buffer.append(text[index:end + 1])
                index = end + 1
            elif char == "`":
                end = find_backtick(text, index + 1)
                self.segment.nested_texts.append(text[index + 1:end])
                buffer.append(text[index:end + 1])
                index = end + 1
            else:
                buffer.append(char)
                index += 1
        raise ParseError("unclosed double quote")

    def read_arithmetic_command(self):
        text = self.text
        end = find_closing(text, self.index + 2, "(", ")")
        if text[end + 1:end + 2] != ")":
            return False
        self.append_expansion(self.index, end + 2, text[self.index + 2:end])
        return True

    def append_expansion(self, start, end, inner):
        self.segment.nested_texts.extend(extract_substitutions(inner))
        self.append(self.text[start:end])
        self.index = end

    def read_dollar(self):
        text = self.text
        index = self.index
        if text.startswith("$((", index):
            end = find_closing(text, index + 2, "(", ")")
            self.append_expansion(index, end + 1, text[index + 3:end])
        elif text.startswith("$(", index):
            end = find_closing(text, index + 2, "(", ")")
            self.segment.nested_texts.append(text[index + 2:end])
            self.append(text[index:end + 1])
            self.index = end + 1
        elif text.startswith("${", index):
            end = find_closing(text, index + 2, "{", "}")
            self.append_expansion(index, end + 1, text[index + 2:end])
        elif text.startswith("$[", index):
            end = find_closing(text, index + 2, "[", "]")
            self.append_expansion(index, end + 1, text[index + 2:end])
        elif text.startswith("$'", index):
            end = index + 2
            while end < len(text) and text[end] != "'":
                end += 2 if text[end] == "\\" else 1
            if end >= len(text):
                raise ParseError("unclosed $' quote")
            self.append_literal(decode_escapes(text[index + 2:end]))
            self.is_word_quoted = True
            self.index = end + 1
        else:
            self.append("$")
            self.index += 1

    def read_operator(self):
        operator = next(op for op in OPERATORS if self.text.startswith(op, self.index))
        self.index += len(operator)
        if operator in WRITE_REDIRECTS or operator in (">&", "<&", "<", "<<", "<<-", "<<<"):
            if self.word is not None and self.current_word().isdigit():
                self.word, self.is_word_quoted = None, False
            self.finish_word()
            self.redirect = {
                ">&": "duplicate", "<&": "duplicate", "<": "read", "<<": "heredoc", "<<-": "heredoc-strip",
                "<<<": "herestring",
            }.get(operator, "write")
        elif operator == "(":
            self.finish_word()
            self.depth += 1
            self.opened = self.depth if self.opened is None else min(self.opened, self.depth)
            self.split(operator)
        elif operator == ")":
            self.finish_word()
            self.depth = max(self.depth - 1, 0)
            self.split(operator)
        else:
            self.split(operator)

    def read_heredocs(self):
        text = self.text
        for delimiter, is_stripped, is_quoted, segment in self.heredocs:
            body = []
            while self.index < len(text):
                newline = text.find("\n", self.index)
                end = len(text) if newline == -1 else newline
                line = text[self.index:end]
                self.index = end + 1
                if (line.lstrip("\t") if is_stripped else line) == delimiter:
                    break
                body.append(line)
            joined = "\n".join(body)
            segment.input_texts.append(joined if is_quoted else HEREDOC_ESCAPE.sub(unescape_heredoc, joined))
            if not is_quoted:
                segment.nested_texts.extend(extract_substitutions(joined))
        self.heredocs = []


def unescape_heredoc(match):
    return "" if match.group(1) == "\n" else match.group(1)


def is_within(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def is_scratch(path):
    return any(is_within(path, root) and path != root for root in SCRATCH_ROOTS)


def is_usable_working_dir(working_dir):
    return bool(working_dir) and working_dir not in ("/", HOME) and working_dir not in SYSTEM_ROOTS


def is_within_ignoring_case(path, root):
    return is_within(path.casefold(), root.casefold())


def is_protected(path, call):
    if path in ("/", HOME) or path in SCRATCH_ROOTS:
        return True
    if is_inside_protected_entry(path, call):
        return True
    if is_within(path, HOME) or is_scratch(path):
        return False
    if is_usable_working_dir(call.working_dir) and is_within(path, call.working_dir):
        return False
    return any(is_within_ignoring_case(path, root) for root in SYSTEM_ROOTS)


def is_contained(path, call):
    return is_scratch(path) or (is_usable_working_dir(call.working_dir) and is_within(path, call.working_dir))


def is_strictly_contained(path, call):
    return is_contained(path, call) and path != call.working_dir


def protected_descendants(path, call):
    return [
        directory for directory in call.protected_dirs
        if directory.casefold() != path.casefold() and is_within_ignoring_case(directory, path)
    ]


def matches_wildcard(name, pattern):
    if "[" in pattern:
        return True
    pattern = re.sub(r"\*+", "*", pattern)
    if len(pattern) - pattern.count("*") > len(name):
        return False
    name_index = pattern_index = 0
    star, mark = -1, 0
    while name_index < len(name):
        if pattern_index < len(pattern) and pattern[pattern_index] == "*":
            star, mark = pattern_index, name_index
            pattern_index += 1
        elif pattern_index < len(pattern) and pattern[pattern_index] in ("?", name[name_index]):
            name_index += 1
            pattern_index += 1
        elif star >= 0:
            mark += 1
            name_index, pattern_index = mark, star + 1
        else:
            return False
    return not pattern[pattern_index:].strip("*")


def can_glob_select(pattern, relative):
    return all(map(matches_wildcard, relative.split("/"), pattern.split("/")))


def glob_target_protected_path(path, call):
    glob_index = first_glob_index(path)
    if glob_index < 0:
        return None
    anchor = os.path.dirname(path[:glob_index]) or "/"
    return glob_selected_protected_path(anchor, path[len(anchor):].lstrip("/"), call)


def glob_selected_protected_path(anchor, pattern, call):
    for directory in protected_descendants(anchor, call):
        relative = os.path.relpath(directory.casefold(), anchor.casefold())
        if can_glob_select(pattern.casefold(), relative):
            return directory
    return None


def expand_known_variables(raw, cwd):
    expanded = raw
    for variable in ("${HOME}", "$HOME"):
        expanded = expanded.replace(variable, HOME)
    if cwd:
        for variable in ("${PWD}", "$PWD"):
            expanded = expanded.replace(variable, cwd)
    if expanded == "~" or expanded.startswith("~/"):
        return HOME + expanded[1:]
    if expanded.startswith("~"):
        return os.path.expanduser(expanded)
    return expanded


def resolve_path(raw, cwd):
    expanded = expand_known_variables(raw, cwd)
    if "$" in expanded or "`" in expanded or expanded.startswith("~") or BRACE_EXPANSION.search(expanded):
        return None
    if not os.path.isabs(expanded):
        if not cwd:
            return None
        expanded = os.path.join(cwd, expanded)
    normalized = re.sub(r"^/+", "/", os.path.normpath(expanded))
    return None if len(normalized) > MAX_PATH_LENGTH else normalized


def is_plain_relative(raw):
    return not raw.startswith(("/", "~")) and not any(char in raw for char in "$`*?[{") and ".." not in raw.split("/")


def is_sensitive_relative(raw):
    if raw.startswith(("/", "~", "$")):
        return False
    parts = raw.split("/")
    is_hidden = any(part.startswith(".") and part != "." for part in parts)
    return is_hidden or parts[-1] in CREDENTIAL_FILE_NAMES or bool(SECRET_FILE.search(raw))


def first_glob_index(path):
    indexes = [path.find(char) for char in "*?[" if char in path]
    return min(indexes) if indexes else -1


def first_runtime_index(text):
    indexes = [index for index in (text.find("$"), text.find("`")) if index >= 0]
    return min(indexes) if indexes else len(text)


def is_runtime_value(raw):
    return first_runtime_index(raw) < len(raw)


def is_inside_protected_entry(path, call):
    return any(is_within_ignoring_case(path, directory) for directory in call.protected_dirs)


def touches_protected_entry(path, call):
    folded = path.casefold()
    is_protected_prefix = len(path) > 1 and any(
        directory.casefold().startswith(folded) for directory in call.protected_dirs
    )
    return is_protected_prefix or is_inside_protected_entry(path, call)


def working_dir_name_problem(literal, call):
    if not literal or call.cwd is None:
        return None
    glob_index = first_glob_index(literal)
    path = os.path.join(call.cwd, literal[:glob_index] if glob_index >= 0 else literal)
    return f"can reach a protected path at {path}" if touches_protected_entry(path, call) else None


def leading_literal_problem(literal, call):
    if "{" in literal:
        return "uses brace expansion"
    if "/" not in literal:
        return working_dir_name_problem(literal, call)
    path = resolve_path(literal.rstrip("/") or "/", call.cwd)
    if path is None:
        return "starts in a directory the hook cannot resolve"
    directory = path if literal.endswith("/") else os.path.dirname(path)
    glob_index = first_glob_index(path)
    if glob_index >= 0:
        directory = os.path.dirname(path[:glob_index]) or "/"
    elif touches_protected_entry(path, call):
        return f"can reach a protected path at {path}"
    if directory in SCRATCH_ROOTS or is_scratch(directory):
        return None
    if is_protected(directory, call) or protected_descendants(directory, call):
        return f"can reach a protected path under {directory}"
    return None


def embedded_literal_paths(expanded):
    for index in range(first_runtime_index(expanded), len(expanded)):
        if expanded[index] == "/":
            literal = expanded[index:index + first_runtime_index(expanded[index:])].rstrip("}")
            glob_index = first_glob_index(literal)
            yield os.path.normpath(literal[:glob_index] if glob_index >= 0 else literal)


def runtime_word_problem(word, call):
    if ".." in word.split("/"):
        return "climbs out of its directory with .."
    for fallback in PARAMETER_FALLBACK.findall(word):
        problem = runtime_word_problem(fallback, call) if fallback else None
        if problem:
            return problem
    expanded = expand_known_variables(word, call.cwd).replace("~/", f"{HOME}/")
    problem = leading_literal_problem(expanded[:first_runtime_index(expanded)], call)
    if problem:
        return problem
    for literal in embedded_literal_paths(expanded):
        if touches_protected_entry(literal, call):
            return f"can expand to the protected path {literal}"
    return None


def bound_values(name, command_text):
    assignments = re.findall(rf"(?:^|[\s;&|('\"]){name}=(\"[^\"]*\"|'[^']*'|[^\s;&|()]*)", command_text)
    loops = re.findall(rf"\bfor\s+{name}\s+in\s+([^;\n]*)", command_text)
    values = assignments + [word for loop in loops for word in loop.split()]
    return [re.sub(r"[\"']", "", value) for value in values]


def has_literal_text(value):
    return bool(re.sub(r"\$\{[^}]*\}|\$\w+|\$|`", "", value).strip())


def substitute_name(raw, words, name, values):
    reference = re.compile(rf"\$\{{{name}(?:[:?#%/^,][^}}]*)?\}}|\${name}(?![A-Za-z0-9_])")
    transform = re.compile(rf"\$\{{{name}(?:[#%/^,]|:[0-9 ])")
    is_followable = not any(has_literal_text(value) or VARIABLE_REFERENCE.search(value) for value in values)
    if any(transform.search(word) for word in words) and not is_followable:
        raise Blocked(f"rm target {raw} trims a value the hook cannot follow")
    return [reference.sub(lambda _match: value, word) for word in words for value in values]


def substitute_bindings(raw, command_text):
    words, seen = [raw], set()
    for _depth in range(MAX_BINDING_DEPTH + 1):
        names = {name for word in words for name in VARIABLE_REFERENCE.findall(word)} - seen
        bound = {name: bound_values(name, command_text) for name in sorted(names)}
        bound = {name: values for name, values in bound.items() if values}
        if not bound:
            return words
        seen |= names
        for name, values in bound.items():
            words = substitute_name(raw, words, name, values)
            if len(words) > MAX_BOUND_WORDS:
                raise Blocked(f"rm target {raw} has too many possible values to check")
    raise Blocked(f"rm target {raw} chains more bindings than the hook follows")


def check_runtime_file_deletion(raw, call):
    for word in [raw] + substitute_bindings(raw, call.command_text):
        problem = runtime_word_problem(word, call)
        if problem:
            raise Blocked(f"rm target {raw} {problem}")


def judge_deletion(raw, is_recursive, call):
    if "{}" in raw and call.placeholders:
        for start in call.placeholders:
            judge_deletion(raw.replace("{}", start), is_recursive, call.derive(placeholders=None))
        return
    if call.from_stdin and is_recursive:
        raise Blocked("recursive rm on paths read from stdin cannot be checked")
    path = resolve_path(raw, call.cwd)
    if path is None and not is_recursive and call.cwd is None and is_plain_relative(raw):
        return
    if path is None and not is_recursive and is_runtime_value(raw):
        check_runtime_file_deletion(raw, call)
        return
    if path is None:
        whole = WHOLE_REFERENCE.match(raw)
        if whole and (whole.group(1) or whole.group(2)) in call.fresh_names:
            return
        raise Blocked(f"cannot resolve the rm target {raw}")
    glob_index = first_glob_index(path)
    if glob_index >= 0:
        anchor = os.path.dirname(path[:glob_index]) or "/"
        if is_protected(anchor, call):
            raise Blocked(f"rm glob {raw} reaches into {anchor}")
        if is_recursive and not is_contained(anchor, call):
            raise Blocked(f"recursive rm of {raw} reaches outside the working directory and temp dirs")
        pattern = path[len(anchor):].lstrip("/")
        if is_recursive and anchor == call.working_dir and not pattern.strip("*?."):
            raise Blocked(f"recursive rm of {raw} wipes the working directory")
        directory = glob_selected_protected_path(anchor, pattern, call)
        if directory:
            raise Blocked(f"rm glob {raw} can select the protected directory {directory}")
        return
    if is_protected(path, call):
        raise Blocked(f"rm target {path} is a system, home or credential path")
    if is_recursive and protected_descendants(path, call):
        raise Blocked(f"recursive rm of {path} deletes a protected directory inside it")
    if is_recursive and not is_strictly_contained(path, call):
        raise Blocked(f"recursive rm of {path} is outside the working directory and temp dirs")


def check_runtime_write_prefix(raw, call):
    expanded = expand_known_variables(raw, call.cwd).replace("~/", f"{HOME}/")
    literal = expanded[:first_runtime_index(expanded)]
    glob_index = first_glob_index(literal)
    literal = literal[:glob_index] if glob_index >= 0 else literal
    path = resolve_path(literal, call.cwd) if literal else None
    if path and touches_protected_entry(path, call):
        raise Blocked(f"write target {raw} can reach the protected path {path}")


def check_write_target(raw, call):
    path = resolve_path(raw, call.cwd)
    if path is None and is_runtime_value(raw):
        check_runtime_write_prefix(raw, call)
        for word in substitute_bindings(raw, call.command_text):
            if not is_runtime_value(word):
                check_write_target(word, call)
    if path is None and call.cwd is None and is_sensitive_relative(raw):
        raise Blocked(f"cannot tell which directory the relative write to {raw} lands in")
    if path is None or path in DEVICE_SINKS or path.startswith("/dev/fd/"):
        return
    is_rc_file = os.path.basename(path) in SHELL_RC_FILES and os.path.dirname(path) == HOME
    if is_rc_file or is_within(path, os.path.join(HOME, FISH_CONFIG_DIR)):
        raise Blocked(f"writes to the shell config file {path}")
    if is_protected(path, call):
        raise Blocked(f"writes to {path}, a system, home or credential path")
    container = path[:-2] if path.endswith("/*") else path
    if container != HOME and protected_descendants(container, call):
        raise Blocked(f"writes into {container}, which holds a protected path")
    directory = glob_target_protected_path(container, call)
    if directory:
        raise Blocked(f"write target {raw} can select the protected path {directory}")


def positionals(arguments):
    return [argument for argument in arguments if not argument.startswith("-") or argument == "-"]


def has_short_flag(arguments, letter, long_names=()):
    return any(
        argument in long_names or (argument.startswith("-") and not argument.startswith("--") and letter in argument[1:])
        for argument in arguments
    )


def skip_options(arguments, value_options=()):
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--":
            return arguments[index + 1:]
        if not argument.startswith("-") or argument == "-":
            return arguments[index:]
        index += 2 if argument in value_options else 1
    return []


def check_rm(arguments, call):
    options, targets = [], []
    for index, argument in enumerate(arguments):
        if argument == "--":
            targets.extend(arguments[index + 1:])
            break
        (options if argument.startswith("-") and len(argument) > 1 else targets).append(argument)
    is_recursive = "--recursive" in options or has_short_flag(options, "r") or has_short_flag(options, "R")
    if call.from_stdin and is_recursive:
        raise Blocked("recursive rm on paths read from stdin cannot be checked")
    for target in targets:
        judge_deletion(target, is_recursive, call)


def check_single_deletion(arguments, call):
    for argument in positionals(arguments):
        judge_deletion(argument, False, call)


def has_find_filter(expression):
    tests = list(itertools.takewhile(lambda word: word not in FIND_ACTIONS, expression))
    if FIND_ALTERNATIVES & set(expression[len(tests):]):
        return False
    branches = [[]]
    for word in tests:
        if word in FIND_ALTERNATIVES:
            branches.append([])
        else:
            branches[-1].append(word)
    return all(any(is_narrowing_test(branch, index) for index in range(len(branch))) for branch in branches)


def is_narrowing_test(words, index):
    word = words[index]
    if word in FIND_NAME_TESTS:
        pattern = words[index + 1] if index + 1 < len(words) else ""
        return bool(pattern.strip("*"))
    return word in FIND_FILTERS or word.startswith("-newer")


def check_find(arguments, call):
    expression = skip_options(arguments, ("-D", "-O"))
    starts = []
    while expression and not expression[0].startswith("-") and expression[0] not in ("(", "!", ")", ","):
        starts.append(expression.pop(0))
    resolved = [resolve_path(start, call.cwd) for start in starts or ["."]]
    has_filter = has_find_filter(expression)
    if "-delete" in expression:
        for path in resolved:
            if path is None or is_protected(path, call) or not is_contained(path, call):
                raise Blocked("find -delete outside the working directory and temp dirs")
            if path == call.working_dir and not has_filter:
                raise Blocked("find -delete with no filter wipes the working directory")
            if protected_descendants(path, call):
                raise Blocked(f"find -delete under {path} reaches a protected directory")
    index = 0
    while index < len(expression):
        if expression[index] in ("-exec", "-execdir", "-ok", "-okdir"):
            end = index + 1
            while end < len(expression) and expression[end] not in (";", "+"):
                end += 1
            known = [
                f"{path}/{'entry' if has_filter and not protected_descendants(path, call) else '*'}"
                for path in resolved if path
            ]
            inner = call.derive(placeholders=known, from_stdin=call.from_stdin or len(known) < len(resolved))
            analyze_words(expression[index + 1:end], inner)
            index = end
        index += 1


def check_sudo(arguments, call):
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        flag = arguments[index]
        if flag == "--":
            index += 1
            break
        if flag in ("-p", "--prompt"):
            index += 2
        elif flag.startswith("--prompt=") or SUDO_FLAG.match(flag) or flag in ("--non-interactive", "--stdin"):
            index += 1
        else:
            raise Blocked(f"sudo option {flag} is not allowed")
    command = arguments[index:]
    if command == ["true"]:
        return
    if command[:2] == ["apt-get", "update"] and all(flag in APT_FLAGS for flag in command[2:]):
        return
    if command[:2] == ["apt-get", "install"]:
        packages = [word for word in command[2:] if word not in APT_FLAGS]
        if packages and all(APT_PACKAGE.match(package) for package in packages):
            return
    raise Blocked("sudo is limited to 'sudo -n true', 'sudo apt-get update' and 'sudo apt-get install -y <package>'")


def check_systemctl(arguments, call):
    if any(argument in ("-H", "--host", "-M", "--machine") or argument.startswith(("--host=", "--machine="))
           for argument in arguments):
        raise Blocked("systemctl against another host or machine")
    if "--user" in arguments and "--system" not in arguments:
        return
    verbs = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        index += 2 if argument in SYSTEMCTL_VALUE_OPTIONS else 1
        if not argument.startswith("-"):
            verbs.append(argument)
    if verbs and verbs[0] not in SYSTEMCTL_READ_VERBS:
        raise Blocked(f"systemctl {verbs[0]} changes a system unit")


def check_service(arguments, call):
    if arguments and arguments != ["--status-all"] and not (len(arguments) == 2 and arguments[1] == "status"):
        raise Blocked("service changes a system service")


def git_config_settings(arguments):
    settings = []
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        option = arguments[index]
        following = arguments[index + 1] if index + 1 < len(arguments) else ""
        if option == "-c":
            key, _, value = following.partition("=")
            settings.append((key.strip(), value.strip()))
        elif option == "--config-env" or option.startswith("--config-env="):
            setting = following if option == "--config-env" else option.split("=", 1)[1]
            settings.append((setting.split("=", 1)[0].strip(), None))
        index += 2 if option in GIT_VALUE_OPTIONS else 1
    return settings


def is_harmless_git_value(value):
    if value is None:
        return False
    if value.lower() in GIT_HARMLESS_CONFIG_VALUES:
        return True
    words = value.split()
    if not words or SHELL_METACHARACTERS.search(value):
        return False
    return words[0] in GIT_SAFE_PAGERS and all(GIT_PAGER_FLAG.match(word) for word in words[1:])


def is_git_command_option(option, subcommand):
    name = option.split("=", 1)[0]
    is_short_bundle = option.startswith("-") and not option.startswith("--")
    if subcommand == "clone" and is_short_bundle and "u" in option[1:]:
        return True
    return len(name) >= GIT_COMMAND_OPTION_SHORTEST and any(command.startswith(name) for command in GIT_COMMAND_OPTIONS)


def check_git_assignments(words):
    for word in words:
        if GIT_CONFIG_ENVIRONMENT.match(word):
            raise Blocked("GIT_CONFIG_* environment settings can run another command")
        setting = GIT_COMMAND_ENVIRONMENT.match(word)
        if setting and not is_harmless_git_value(setting.group(1)):
            raise Blocked(f"{word.split('=', 1)[0]} makes git run another command")
        location = GIT_PATH_ENVIRONMENT.match(word)
        if location and location.group(1) not in GIT_SAFE_PATH_VALUES:
            raise Blocked(f"{word.split('=', 1)[0]} points git at config or programs that can run another command")


def check_git_setting(key, value):
    if GIT_COMMAND_CONFIG.match(key) and not is_harmless_git_value(value):
        raise Blocked(f"git -c {key} can run another command or hide the real subcommand")
    if GIT_MIRROR_CONFIG.match(key) and (value is None or value.lower() not in GIT_FALSE_VALUES):
        raise Blocked(f"git -c {key} turns a push into a mirror push that deletes remote refs")


def check_git(arguments, call):
    for key, value in git_config_settings(arguments):
        check_git_setting(key, value)
    rest = skip_options(arguments, GIT_VALUE_OPTIONS)
    if not rest:
        return
    subcommand, options = rest[0], rest[1:]
    transport_options = itertools.takewhile(lambda option: option != "--", options)
    if subcommand in GIT_TRANSPORT_SUBCOMMANDS and any(is_git_command_option(option, subcommand) for option in transport_options):
        raise Blocked(f"git {subcommand} with --upload-pack, --receive-pack or --exec runs another command")
    if subcommand == "clone":
        for setting in option_values(options, "c", ("--config",)):
            key, _, value = setting.partition("=")
            check_git_setting(key.strip(), value.strip())
    if subcommand == "submodule" and "foreach" in options:
        command = skip_options(options[options.index("foreach") + 1:])
        analyze_text(" ".join(command), call.derive(cwd=None, nesting=call.nesting + 1, segment=None))
    if subcommand == "reset" and any(is_long_option(option, "--hard", 3) for option in options):
        raise Blocked("git reset --hard discards uncommitted work")
    if subcommand == "push" and any(is_long_option(option, "--mirror", 3) for option in options):
        raise Blocked("git push --mirror overwrites and deletes remote refs")
    if subcommand in ("rebase", "cherry-pick") and not GIT_RECOVERY_OPTIONS & set(options):
        raise Blocked(f"git {subcommand} rewrites history")
    if subcommand == "push":
        for option in options:
            is_short_force = option.startswith("-") and not option.startswith("--") and "f" in option[1:]
            is_force_refspec = option.startswith("+") and len(option) > 1
            if option in ("--force", "--force=true") or is_short_force or is_force_refspec:
                raise Blocked("git push --force can destroy remote work; --force-with-lease is allowed")


def is_long_option(option, name, shortest):
    return len(option) >= shortest and name.startswith(option)


def check_docker(program, arguments, call):
    if program == "docker-compose":
        check_compose(arguments)
        return
    rest = skip_options(arguments, ("-H", "--host", "--context", "-c", "--config", "-l", "--log-level"))
    if not rest:
        return
    subcommand, tail = rest[0], rest[1:]
    if subcommand == "compose":
        check_compose(tail)
        return
    if subcommand in ("system", "container", "image", "volume", "network", "builder", "buildx") and tail[:1] == ["prune"]:
        raise Blocked(f"docker {subcommand} prune deletes data in bulk")
    if subcommand in ("volume", "network") and tail[:1] in (["rm"], ["remove"]):
        raise Blocked(f"docker {subcommand} rm deletes data")
    if subcommand == "container" and tail:
        subcommand, tail = tail[0], tail[1:]
    if subcommand == "image" and tail:
        subcommand, tail = ("rmi" if tail[0] in ("rm", "remove") else tail[0]), tail[1:]
    if subcommand in ("rm", "rmi") and has_short_flag(tail, "f", ("--force",)):
        raise Blocked(f"docker {subcommand} --force")
    is_runtime_selection = (
        call.from_stdin or any("$(" in word or "`" in word for word in tail) or "--all" in tail or "-a" in tail
    )
    if subcommand in ("rm", "stop", "kill") and is_runtime_selection:
        raise Blocked(f"docker {subcommand} on containers chosen at runtime")


def check_compose(arguments):
    rest = skip_options(arguments, ("-f", "--file", "-p", "--project-name", "--profile", "--env-file", "--project-directory"))
    if rest and rest[0] in ("down", "rm") and has_short_flag(rest[1:], "v", ("--volumes",)):
        raise Blocked(f"docker compose {rest[0]} -v deletes volumes")


def check_package_manager(arguments, call):
    is_global = any(
        argument in ("-g", "--global", "--location=global") or (argument.startswith("--global=") and argument != "--global=false")
        for argument in arguments
    )
    if (is_global or arguments[:1] == ["global"]) and any(argument in UNINSTALL_VERBS for argument in arguments):
        raise Blocked("global package removal")


def check_permissions(program, arguments, call):
    targets = positionals(arguments)
    is_reference = any(argument.startswith("--reference") for argument in arguments)
    is_recursive = has_short_flag(arguments, "R", ("--recursive",))
    if program == "chmod":
        targets = [target for target in targets if not CHMOD_MODE.match(target)]
    elif not is_reference:
        targets = targets[1:]
    for target in targets:
        path = resolve_path(target, call.cwd)
        if path and is_protected(path, call):
            raise Blocked(f"{program} on {path}, a system, home or credential path")
        if path and is_recursive and protected_descendants(path, call):
            raise Blocked(f"recursive {program} on {path} changes a protected path inside it")
        selected = glob_target_protected_path(path, call) if path else None
        if selected:
            raise Blocked(f"{program} on {target} can select the protected path {selected}")


def check_kill(program, arguments, call):
    if program == "kill" and any(argument in ("1", "-1") for argument in positionals(arguments) + arguments[-1:]):
        raise Blocked("kill targets PID 1 or every process")
    if program in ("killall", "pkill") and any(name in ("init", "systemd", "launchd") for name in arguments):
        raise Blocked(f"{program} targets a critical system process")


def target_directory(arguments):
    for index, argument in enumerate(arguments):
        following = arguments[index + 1] if index + 1 < len(arguments) else None
        if argument.startswith("--target-directory="):
            return argument.split("=", 1)[1]
        if argument == "--target-directory":
            return following
        if argument.startswith("-") and not argument.startswith("--") and "t" in argument[1:]:
            return argument[argument.index("t", 1) + 1:] or following
    return None


def check_copies(program, arguments, call):
    targets = positionals(arguments)
    directory = target_directory(arguments) if program in ("cp", "mv", "ln", "install") else None
    if directory is not None:
        sources = list(targets)
        if directory in sources:
            sources.remove(directory)
        written = [os.path.join(directory, os.path.basename(source)) for source in sources]
        written += sources if program == "mv" else []
    elif program in ("tee", "mv"):
        written = targets
    elif program == "dd":
        written = [argument[3:] for argument in arguments if argument.startswith("of=")]
    elif program == "truncate":
        written = skip_options(arguments, ("-s", "--size", "-r", "--reference"))
    elif program == "sed":
        written = targets[1:] if any(a.startswith(("-i", "--in-place")) for a in arguments) else []
    else:
        written = targets[-1:] if len(targets) > 1 else []
    for target in written:
        check_write_target(target, call)


def check_perl(arguments, call):
    has_code_option = False
    files = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--":
            files.extend(arguments[index + 1:])
            break
        if argument.startswith("-") and not argument.startswith(("--", "-i", "-M", "-I")) and argument[-1] in "eE":
            has_code_option = True
            index += 2
            continue
        if not argument.startswith("-") or argument == "-":
            files.append(argument)
        index += 1
    is_in_place = any(
        argument.startswith("-") and not argument.startswith(("--", "-e", "-E", "-M", "-I")) and "i" in argument[1:]
        for argument in arguments
    )
    if is_in_place:
        for target in files if has_code_option else files[1:]:
            check_write_target(target, call)


def option_values(arguments, short, long_names):
    values = []
    for index, argument in enumerate(arguments):
        following = arguments[index + 1] if index + 1 < len(arguments) else None
        name, separator, attached = argument.partition("=")
        if name in long_names:
            values.append(attached if separator else following)
        elif short and argument.startswith("-") and not argument.startswith("--") and short in argument[1:]:
            values.append(argument[argument.index(short, 1) + 1:] or following)
    return [value for value in values if value]


def is_tar_extraction(arguments):
    is_old_style = bool(arguments) and not arguments[0].startswith("-") and "x" in arguments[0]
    return is_old_style or any(
        argument in ("--extract", "--get") or (argument.startswith("-") and not argument.startswith("--") and "x" in argument[1:])
        for argument in arguments
    )


def tar_archive_targets(arguments):
    bundle, targets, rest = "", [], arguments
    if arguments and not arguments[0].startswith("-"):
        bundle, values = arguments[0], arguments[1:]
        value_letters = [letter for letter in bundle if letter in TAR_VALUE_LETTERS]
        targets = [value for letter, value in zip(value_letters, values) if letter == "f"]
        rest = values[len(value_letters):]
    is_writing = bool(TAR_WRITE_MODES & set(bundle)) or any(
        argument in TAR_WRITE_OPTIONS
        or (argument.startswith("-") and not argument.startswith("--") and TAR_WRITE_MODES & set(argument[1:]))
        for argument in rest
    )
    return targets + option_values(rest, "f", ("--file",)) if is_writing else []


def check_download_targets(program, arguments, call):
    file_short, file_names, directory_short, directory_names = DOWNLOAD_OUTPUTS[program]
    if program == "tar" and not is_tar_extraction(arguments):
        for archive in tar_archive_targets(arguments):
            check_write_target(archive, call)
        return
    directories = option_values(arguments, directory_short, directory_names)
    for directory in directories:
        if program in ARCHIVE_TOOLS and resolve_path(directory, call.cwd) in ("/", HOME):
            raise Blocked(f"{program} extracts into {directory}, which can overwrite system or home files")
        check_write_target(os.path.join(directory, "*"), call)
    for target in option_values(arguments, file_short, file_names):
        check_write_target(target, call)
        if program == "curl":
            for directory in directories:
                check_write_target(os.path.join(directory, target), call)


def check_mac_settings(program, arguments, call):
    if program == "launchctl" and arguments[:1] and arguments[0] in LAUNCHCTL_CHANGE_VERBS:
        raise Blocked(f"launchctl {arguments[0]} changes a system service")
    verb = skip_options(arguments, ("-host",))[:1]
    if program == "defaults" and verb and verb[0] in ("write", "delete", "import", "rename"):
        raise Blocked(f"defaults {verb[0]} changes system settings")
    if program == "scutil" and any(argument.startswith("--set") for argument in arguments):
        raise Blocked("scutil --set changes system settings")
    if program == "networksetup" and not all(argument.startswith(NETWORKSETUP_READ_PREFIXES) for argument in arguments[:1]):
        raise Blocked("networksetup changes network settings")


def check_crontab(arguments, call):
    rest = list(arguments)
    if "-u" in rest[:-1]:
        index = rest.index("-u")
        del rest[index:index + 2]
    if rest != ["-l"]:
        raise Blocked("crontab can only be listed with -l")


def shell_command_text(arguments):
    has_command_flag = has_stdin_flag = False
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument in SHELL_VALUE_OPTIONS:
            index += 2
            continue
        if argument.startswith("-") and not argument.startswith("--") and len(argument) > 1:
            has_command_flag = has_command_flag or "c" in argument[1:]
            has_stdin_flag = has_stdin_flag or "s" in argument[1:]
        elif not argument.startswith("-"):
            if has_command_flag:
                return ("text", argument)
            return ("stdin", None) if has_stdin_flag else ("file", argument)
        index += 1
    return ("stdin", None)


def leading_command_text(arguments, value_options):
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        following = arguments[index + 1] if index + 1 < len(arguments) else ""
        if argument == "--":
            return None, arguments[index + 1:]
        if not argument.startswith("-") or argument == "-":
            break
        if argument.startswith("--command="):
            return argument.split("=", 1)[1], []
        if argument == "--command":
            return following, []
        if not argument.startswith("--") and "c" in argument[1:]:
            return argument[argument.index("c", 1) + 1:] or following, []
        index += 2 if argument in value_options else 1
    return None, arguments[index:]


def unwrap(program, arguments, call):
    if program == "env":
        index = 0
        while index < len(arguments):
            argument = arguments[index]
            if argument in ("-S", "--split-string") or argument.startswith(("-S", "--split-string=")):
                text = arguments[index + 1] if argument in ("-S", "--split-string") else argument.split("=", 1)[-1] if "=" in argument else argument[2:]
                analyze_text(text, call.derive(nesting=call.nesting + 1))
                return None, call
            if argument in ("-u", "--unset"):
                index += 2
            elif argument in ("-C", "--chdir") or argument.startswith("--chdir="):
                call = call.derive(cwd=None)
                index += 1 if "=" in argument else 2
            elif argument.startswith("-"):
                index += 1
            elif ASSIGNMENT.match(argument):
                check_git_assignments([argument])
                index += 1
            else:
                break
        return arguments[index:], call
    nested = call.derive(nesting=call.nesting + 1)
    if program in ("flock", "script"):
        value_options = SCRIPT_VALUE_OPTIONS if program == "script" else FLOCK_VALUE_OPTIONS
        command_text, operands = leading_command_text(arguments, value_options)
        if command_text is None and program == "flock" and operands[1:2] in (["-c"], ["--command"]):
            command_text = " ".join(operands[2:3])
        if command_text is not None:
            analyze_text(command_text, nested)
            return None, call
        return (operands[1:] or None), call
    if program in ("chrt", "taskset") and any(a in ("-p", "--pid") for a in arguments):
        return None, call
    if program == "watch":
        analyze_text(" ".join(skip_options(arguments, ("-n", "--interval"))), nested)
        return None, call
    if program in ("timeout", "chrt", "taskset"):
        value_options = ("-s", "--signal", "-k", "--kill-after")
        return skip_options(arguments, value_options)[1:], call
    if program == "xargs":
        value_options = ("-n", "-L", "-P", "-s", "-I", "-E", "-d", "-a", "--max-args", "--max-procs", "--delimiter")
        return skip_options(arguments, value_options), call.derive(from_stdin=True)
    value_options = {"nice": ("-n",), "ionice": ("-c", "-n"), "stdbuf": ("-i", "-o", "-e"), "exec": ("-a",)}
    if program in ("command",) and any(argument in ("-v", "-V") for argument in arguments):
        return None, call
    return skip_options(arguments, value_options.get(program, ())), call


WRAPPERS = {
    "env", "nice", "ionice", "timeout", "nohup", "stdbuf", "command", "builtin", "exec", "xargs", "caffeinate", "time",
    "setsid", "flock", "chrt", "taskset", "watch", "script",
}
RULES = {
    "rm": check_rm,
    "unlink": check_single_deletion,
    "shred": check_single_deletion,
    "find": check_find,
    "sudo": check_sudo,
    "systemctl": check_systemctl,
    "service": check_service,
    "git": check_git,
    "crontab": check_crontab,
    "perl": check_perl,
}
PROGRAM_RULES = {
    **{name: check_docker for name in ("docker", "podman", "docker-compose")},
    **{name: check_permissions for name in ("chmod", "chown", "chgrp")},
    **{name: check_kill for name in ("kill", "killall", "pkill")},
    **{name: check_copies for name in ("tee", "cp", "mv", "ln", "install", "dd", "truncate", "sed", "rsync")},
    **{name: check_download_targets for name in DOWNLOAD_OUTPUTS},
    **{name: check_mac_settings for name in ("launchctl", "defaults", "scutil", "networksetup")},
}


def strip_prefixes(words):
    while words:
        first = words[0]
        if ASSIGNMENT.match(first):
            check_git_assignments([first])
            words = words[1:]
        elif first in RESERVED_WORDS:
            words = words[1:]
        elif first == "function":
            words = words[2:]
        elif first == "coproc":
            words = words[2:] if len(words) > 2 and words[2] == "{" else words[1:]
        else:
            return words
    return words


def strip_sql_comments(text):
    parts = []
    index = 0
    block = line = None
    while index < len(text):
        if block is None or 0 <= block < index:
            block = text.find("/*", index)
        if line is None or 0 <= line < index:
            line = text.find("--", index)
        starts = [start for start in (block, line) if start >= 0]
        if not starts:
            break
        start = min(starts)
        parts.append(text[index:start] + " ")
        closer, width = ("*/", 2) if start == block else ("\n", 0)
        end = text.find(closer, start + 2)
        index = len(text) if end < 0 else end + width
    parts.append(text[index:])
    return "".join(parts)


def sql_candidates(text):
    candidates = [text]
    if text.startswith("--") and "=" in text:
        candidates.append(text.split("=", 1)[1])
    elif text.startswith("-") and len(text) > 2:
        candidates.append(text[2:])
    return candidates + [strip_sql_comments(candidate) for candidate in candidates]


def outer_clause(text):
    depth = 0
    kept = []
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)
        elif depth == 0:
            kept.append(char)
    return SQL_RETURNING.split("".join(kept), 1)[0]


def is_destructive_sql(text):
    for candidate in sql_candidates(text):
        if DATASTORE_WIPE.search(candidate):
            return True
        for statement in candidate.split(";"):
            statement = statement.strip()
            if SQL_DESTRUCTIVE_STATEMENT.search(statement):
                return True
            delete = SQL_DELETE.search(statement)
            if delete and not SQL_REAL_WHERE.search(outer_clause(SQL_QUOTED.sub("''", statement[delete.end():]))):
                return True
    return False


def is_fork_bomb(text):
    for match in FUNCTION_DEFINITION.finditer(text):
        name = re.escape(match.group(1) or match.group(2))
        body = text[match.end():match.end() + FUNCTION_BODY_WINDOW].split("}", 1)[0]
        if re.search(rf"(?<![\w-]){name}\s*[|&]\s*{name}(?![\w-])", body):
            return True
    return is_background_loop(text)


def matching_loop_end(text, start):
    depth = 1
    for keyword in LOOP_KEYWORD.finditer(text, start):
        depth += 1 if keyword.group(1) == "do" else -1
        if depth == 0:
            return keyword
    return None


def is_background_loop(text):
    unquoted = QUOTE_OR_COMMENT.sub(lambda match: "" if match.group(0).startswith("#") else "''", text)
    position = 0
    while True:
        loop = WHILE_TRUE.search(unquoted, position)
        if loop is None:
            return False
        end = matching_loop_end(unquoted, loop.end())
        body_end = end.start(1) if end else len(unquoted)
        if BACKGROUND_AMPERSAND.search(unquoted, loop.end(), body_end):
            return True
        if end is None:
            return False
        if TRAILING_AMPERSAND.match(unquoted, end.end()):
            return True
        position = end.end()


def decode_escape(match):
    code = match.group(1)
    if code[0] in "xuU" and len(code) > 1:
        value = int(code[1:], 16)
        return chr(value) if value <= MAX_CODE_POINT else match.group(0)
    if code[0] == "c" and len(code) > 1:
        return chr(ord(code[1]) & CONTROL_CHARACTER_MASK)
    if code[0] in "01234567":
        return chr(int(code, 8) % 256)
    return ESCAPED_CHARACTERS.get(code, match.group(0))


def decode_escapes(text, pattern=SHELL_ESCAPE):
    return pattern.sub(decode_escape, text)


def render_printf(arguments):
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    if not arguments:
        return ""
    values = arguments[1:]
    position = 0

    def next_value():
        nonlocal position
        position += 1
        return values[position - 1] if position <= len(values) else ""

    def substitute(match):
        width, precision, conversion = match.groups()
        if conversion is None:
            return "%"
        if width == "*":
            next_value()
        if precision == "*":
            precision = next_value()
            if not precision.isdigit():
                raise Blocked("a printf precision piped into a shell cannot be checked")
        value = next_value()
        if conversion == "b":
            value = decode_escapes(value, ECHO_ESCAPE)
        if conversion == "c":
            return value[:1]
        return value if precision is None else value[:int(precision or 0)]

    form = decode_escapes(arguments[0])
    pieces = []
    length = 0
    while True:
        start = position
        piece = PRINTF_DIRECTIVE.sub(substitute, form)
        pieces.append(piece)
        length += len(piece)
        if length > MAX_COMMAND_LENGTH:
            raise Blocked("printf output piped into a shell is too long to check")
        if position >= len(values) or position == start:
            return "".join(pieces)


def emitted_texts(words, input_texts):
    words = strip_prefixes(words)
    if not words:
        return []
    program, arguments = os.path.basename(words[0]), words[1:]
    if program == "echo":
        flags = []
        while arguments and ECHO_FLAGS.match(arguments[0]):
            flags.append(arguments[0])
            arguments = arguments[1:]
        text = " ".join(arguments)
        return [text, decode_escapes(text, ECHO_ESCAPE)] if any("e" in flag for flag in flags) else [text]
    if program == "printf":
        text = " ".join(arguments)
        return [text, decode_escapes(text), decode_escapes(text, ECHO_ESCAPE), render_printf(arguments)]
    if program == "cat" and all(argument == "-" for argument in positionals(arguments)):
        return list(input_texts)
    return []


def analyze_fed_script(source, call):
    if source is None or source in STDIN_SOURCES:
        texts = call.segment.input_texts if call.segment is not None else []
    elif source.startswith("<(") and source.endswith(")"):
        segments = CommandParser(source[2:-1]).parse()
        texts = [text for segment in segments for text in emitted_texts(segment.words, segment.input_texts)]
    else:
        return
    for text in texts:
        analyze_text(text, call.derive(nesting=call.nesting + 1, segment=None))


def reads_script_from_stdin(command):
    if not command:
        return False
    program, arguments = command[0], command[1:]
    if program in SHELLS:
        mode, source = shell_command_text(arguments)
        return mode == "stdin" or (mode == "file" and source in STDIN_SOURCES)
    operands = positionals(arguments)
    return program in ("source", ".") and bool(operands) and operands[0] in STDIN_SOURCES


def check_container_shell(arguments, call):
    shell_positions = [
        index for index, word in enumerate(arguments)
        if os.path.basename(word) in SHELLS and "=" not in word and ":" not in word
    ]
    for index, following in zip(shell_positions, shell_positions[1:] + [len(arguments)]):
        mode, text = shell_command_text(arguments[index + 1:following])
        if mode == "text":
            check_container_script(text)
        elif mode == "stdin" and call.segment is not None:
            for input_text in call.segment.input_texts:
                check_container_script(input_text)


def check_container_script(text):
    segments = CommandParser(text).parse()
    commands = [strip_prefixes(segment.words) for segment in segments]
    programs = {os.path.basename(command[0]) for command in commands if command}
    texts = [text for segment in segments for text in segment.words + segment.input_texts + segment.nested_texts]
    if programs & DB_CLIENTS and any(is_destructive_sql(text) for text in texts):
        raise Blocked("destructive SQL sent to a database client inside a container")


def analyze_words(words, call):
    words = strip_prefixes(words)
    for _ in range(MAX_WRAPPERS):
        if not words or os.path.basename(words[0]) not in WRAPPERS:
            break
        program = os.path.basename(words[0])
        inner, call = unwrap(program, words[1:], call)
        if not inner:
            return [program]
        words = strip_prefixes(inner)
    else:
        raise Blocked("wrapper commands nest too deeply to check")
    if not words:
        return []
    program = os.path.basename(words[0])
    arguments = words[1:]
    if program in EXPORT_COMMANDS:
        check_git_assignments(argument for argument in arguments if ASSIGNMENT.match(argument))
    if program in ESCALATION_TOOLS:
        raise Blocked(f"{program} runs commands as another user")
    if program in FIREWALL_TOOLS:
        raise Blocked("firewall configuration change")
    if program.startswith("mkfs") or program in DISK_TOOLS:
        raise Blocked(f"{program} can destroy a disk or database")
    is_runlevel_change = words[0] in INIT_COMMANDS and bool(arguments) and bool(RUNLEVEL.match(arguments[0]))
    if program in POWER_TOOLS or is_runlevel_change:
        raise Blocked(f"{program} shuts down or restarts the machine")
    if program == "mysqladmin" and "drop" in [argument.lower() for argument in arguments]:
        raise Blocked("mysqladmin drop deletes a database")
    invoked = {program} | ({os.path.basename(word) for word in arguments} if program in CONTAINER_TOOLS else set())
    if invoked & DB_CLIENTS and any(is_destructive_sql(argument) for argument in arguments):
        raise Blocked("destructive SQL sent to a database client")
    if program in CONTAINER_TOOLS:
        check_container_shell(arguments, call)
    if program in PACKAGE_MANAGERS:
        check_package_manager(arguments, call)
    nested = call.derive(nesting=call.nesting + 1)
    if program in SHELLS:
        mode, text = shell_command_text(arguments)
        if mode == "text":
            analyze_text(text, nested)
        else:
            analyze_fed_script(text, call)
    if program in ("source", ".") and positionals(arguments):
        analyze_fed_script(positionals(arguments)[0], call)
    if program == "alias":
        for argument in arguments:
            if "=" in argument:
                analyze_text(argument.split("=", 1)[1], nested)
    if program == "eval":
        analyze_text(" ".join(arguments), nested)
    trap_arguments = arguments[1:] if arguments[:1] == ["--"] else arguments
    if program == "trap" and trap_arguments and trap_arguments[0] not in ("-l", "-p", "-"):
        analyze_text(trap_arguments[0], call.derive(nesting=call.nesting + 1))
    if program in RULES:
        RULES[program](arguments, call)
    if program in PROGRAM_RULES:
        PROGRAM_RULES[program](program, arguments, call)
    return [program] + arguments


def changed_directory(command, cwd, is_cdpath_set):
    program = command[0] if command else ""
    if program == "popd":
        return None
    if program == "eval":
        return None if any(EVAL_DIRECTORY_CHANGE.search(argument) for argument in command[1:]) else cwd
    if program not in ("cd", "pushd"):
        return cwd
    targets = [argument for argument in command[1:] if argument not in ("-L", "-P", "-e", "-@", "--")]
    if not targets:
        return HOME
    target = targets[0]
    is_cdpath_search = is_cdpath_set and target not in (".", "..") and not target.startswith(("/", "~", "./", "../"))
    return None if target == "-" or is_cdpath_search else resolve_path(target, cwd)


def is_runtime_program(program):
    if "{" in program and "," in program and BRACED_PROGRAM.fullmatch(program):
        return True
    return is_runtime_value(program) and ("/" not in program or bool(re.search(r"[\s`]", program)))


def names_set_by(program, arguments):
    attached = ATTACHED_NAME.get(program)
    names = [match.group(1) for match in map(attached.match, arguments) if match] if attached else []
    return names + [name for argument in arguments for name in NAME.findall(argument.partition("=")[0])]


def names_set_by_handler(arguments):
    handler, *signals = (arguments[1:] if arguments[:1] == ["--"] else arguments) or [""]
    is_delayed = all(re.sub("^SIG", "", signal.upper()) in ("EXIT", "0") for signal in signals if signal)
    return settled_names(CommandParser(handler).parse(), handler) if is_delayed else None


def names_set_by_arithmetic(command_text):
    expressions = [
        part.rpartition(closer)[0] or part
        for opener, closer in (("((", "))"), ("[", "]"))
        for part in command_text.split(opener)[1:]
    ]
    return {name for text in expressions if ARITHMETIC_UPDATE.search(text) for name in ARITHMETIC_NAME.findall(text)}


def can_set_through_option(program, arguments):
    if program == "printf":
        return bool(RUNTIME_OPTION.match(arguments[0]))
    options = itertools.takewhile(
        lambda argument: argument != "--" and (argument.startswith("-") or RUNTIME_OPTION.match(argument)), arguments
    )
    literal_options = itertools.takewhile(lambda argument: argument != "--", arguments)
    return any(map(RUNTIME_OPTION.match, options)) or any(re.match(r"-[A-Za-z]*v", option) for option in literal_options)


def can_set_unknown_name(program, arguments):
    if program in UNTRACEABLE_PROGRAMS or is_runtime_program(program):
        return True
    if program == "print" or (program == "printf" and not arguments[0].startswith("-v")):
        return can_set_through_option(program, arguments)
    if any("{" in argument.partition("=")[0] for argument in arguments):
        return True
    if program in EXPORT_COMMANDS and any(re.match(r"-[A-Za-z]*n", argument) for argument in arguments):
        return program != "export"
    if program in ("mapfile", "readarray") and any(re.match(r"-[A-Za-z]*C", argument) for argument in arguments):
        return True
    if program == "wait":
        return any(re.match(r"-[a-z]*p", argument) for argument in arguments)
    return any(is_runtime_value(argument.partition("=")[0]) for argument in arguments)


def settled_names(segments, command_text):
    if SPLIT_REFERENCE.search(command_text):
        return None
    changed = set(DESCRIPTOR_NAME.findall(command_text))
    changed |= names_set_by_arithmetic(command_text)
    assigned = collections.Counter()
    for segment in segments:
        assigned.update(NAME.match(word).group() for word in segment.words if ASSIGNMENT.match(word))
        changed.update(name for keyword, name in zip(segment.words, segment.words[1:]) if keyword in ("for", "select"))
        body = segment.words[2:] if segment.words[:1] == ["function"] else segment.words
        program, *arguments = itertools.dropwhile(
            lambda word: word in PROGRAM_PREFIXES or ASSIGNMENT.match(word), body + [""]
        )
        is_printf_assignment = program == "printf" and any(argument.startswith("-v") for argument in arguments[:1])
        is_setter = program in REASSIGNING_PROGRAMS or is_printf_assignment
        is_checked = is_setter or program in UNTRACEABLE_PROGRAMS | EXPORT_COMMANDS | {"wait", "print", "printf"}
        if (is_checked or is_runtime_program(program)) and can_set_unknown_name(program, arguments):
            return None
        if program == "trap":
            handler_names = names_set_by_handler(arguments)
            if handler_names is None:
                return None
            changed.update(handler_names)
        if is_setter:
            changed.update(names_set_by(program, arguments))
        if (not program or program in EXPORT_COMMANDS) and any(word.startswith("IFS") for word in body):
            return None
    if "IFS" in changed:
        return None
    written = collections.Counter(ASSIGNED_NAME.findall(command_text))
    plain = set(PLAINLY_ASSIGNED_NAME.findall(command_text))
    return {
        name: assigned[name] == written[name] == 1 and name in plain and name not in changed
        for name in set(assigned) | set(written) | changed
    }


def creates_temp_directory(raw):
    options = re.sub(r"[\"'\\]", "", raw.strip("$()")).split()[1:]
    is_directory = "-d" in options or "--directory" in options
    return bool(FRESH_DIRECTORY.match(raw)) and is_directory and not any(map(MKTEMP_WITHOUT_DIRECTORY.match, options))


class BindingState:
    def __init__(self, settled):
        self.settled_names = settled or {}
        self.is_temp_dir_inherited = "TMPDIR" not in self.settled_names and not re.search(r"\s", os.environ.get("TMPDIR", ""))
        self.values = {}
        self.fresh_names = frozenset()
        self.chained = set()
        self.is_skippable = False
        self.is_compound = False
        self.previous = None

    def expand(self, word):
        if len(word) > MAX_PATH_LENGTH or SCRIPT_CHARACTERS.search(word):
            return word
        expanded = PLAIN_REFERENCE.sub(
            lambda match: self.values.get(match.group(1) or match.group(2), match.group()), word
        )
        return expanded if len(expanded) <= MAX_PATH_LENGTH else word

    def advance(self, segment, is_subshell):
        words = segment.words
        self.is_compound = self.is_compound or bool(words and words[0] in COMPOUND_WORDS)
        self.is_skippable = self.is_skippable or self.previous in ("||", ")")
        assignments = [ASSIGNED_VALUE.match(word) for word in (words[1:] if words[:1] == ["export"] else words)]
        can_bind = not (
            segment.has_literal_dollar or self.is_compound or self.is_skippable or is_subshell or segment.depth or segment.is_redirected
        )
        if can_bind and assignments and all(assignments):
            is_expanded_first = words[0] == "export" and len(assignments) > 1
            for name, raw in [assignment.groups() for assignment in assignments]:
                if not (is_expanded_first and is_runtime_value(raw)):
                    self.bind(name, raw)
        if segment.terminator != "&&":
            self.forget(self.chained)
            self.chained = set()
        if segment.terminator not in AND_OR_JOINERS and segment.terminator != ")":
            self.is_skippable = False
        self.previous = segment.terminator

    def bind(self, name, raw):
        if name in UNTRACKED_VARIABLES or not self.settled_names.get(name):
            return
        value = self.expand(raw)
        is_space_free = all(used == "TMPDIR" or used in self.values for used in VARIABLE_REFERENCE.findall(raw))
        is_temp_dir_known = self.is_temp_dir_inherited or "TMPDIR" in self.values
        if creates_temp_directory(raw) and is_space_free and is_temp_dir_known:
            self.fresh_names |= {name}
        elif LITERAL_VALUE.match(value) and len(value) <= MAX_TRACKED_VALUE_LENGTH:
            self.values[name] = value
        if self.previous == "&&":
            self.chained.add(name)

    def forget(self, names):
        self.fresh_names -= names
        for name in names:
            self.values.pop(name, None)


class DirectoryState:
    def __init__(self, directories):
        self.directories = directories
        self.fallback = ()
        self.pending = None

    def advance(self, command, terminator, is_cdpath_set, can_exit):
        changed = merge_directories(
            changed_directory(command, directory, is_cdpath_set) for directory in self.directories
        )
        if self.pending is not None:
            is_exit = can_exit and bool(command) and command[0] in EXIT_COMMANDS
            changed = self.pending if is_exit else merge_directories(changed + self.pending + self.directories)
            self.pending = None
        elif changed != self.directories and terminator == "||":
            self.pending = changed
            changed = self.directories
        elif changed != self.directories and terminator != "&&":
            changed = merge_directories(self.directories + changed)
        elif changed != self.directories:
            self.fallback = merge_directories(self.fallback + self.directories)
        if terminator != "&&" and self.fallback:
            changed = merge_directories(changed + self.fallback)
            self.fallback = ()
        self.directories = changed


def spend_budget(call, kind, amount):
    call.budget[kind] -= amount
    if call.budget[kind] < 0:
        raise Blocked("the command has too many parts to check")


def merge_directories(directories):
    return tuple(dict.fromkeys(directories))[:MAX_DIRECTORY_CANDIDATES + 1]


def decoded_texts(segments, call, nesting):
    texts = []
    for segment in segments:
        texts.extend(emitted_texts(segment.words, segment.input_texts))
        if nesting >= MAX_NESTING:
            continue
        for nested_text in segment.nested_texts:
            spend_budget(call, 1, len(nested_text))
            texts.extend(decoded_texts(CommandParser(nested_text).parse(), call, nesting + 1))
    return texts


def member_programs(command):
    if not command:
        return set()
    programs = {command[0]}
    if command[0] in CONTAINER_TOOLS:
        programs.update(os.path.basename(word) for word in command[1:])
    return programs


def raw_texts(segments):
    return [text for segment in segments for text in segment.words + segment.input_texts + segment.nested_texts]


def check_sql(segments, call):
    if any(is_destructive_sql(text) for text in raw_texts(segments) + decoded_texts(segments, call, 0)):
        raise Blocked("destructive SQL sent to a database client")


def check_secrets(segments):
    if any(SECRET_FILE.search(text) for text in raw_texts(segments)):
        raise Blocked("a network tool in the same pipeline as a secret file")


def check_pipeline(members):
    upstream_end = 0
    consumers = {}
    for position, (segment, command, member_call) in enumerate(members):
        programs = member_programs(command)
        if reads_script_from_stdin(command):
            consumers["reader"] = (position, upstream_end)
        if programs & DB_CLIENTS:
            check_sql([segment], member_call)
            consumers["database"] = (position, upstream_end)
        if programs & NETWORK_TOOLS:
            check_secrets([segment])
            consumers["network"] = (position, upstream_end)
        if segment.terminator in PIPE_TERMINATORS:
            upstream_end = position + 1
    upstream = {kind: [segment for segment, _, _ in members[:end]] for kind, (_, end) in consumers.items()}
    if "reader" in consumers:
        reader_call = members[consumers["reader"][0]][2]
        for earlier in upstream["reader"]:
            for text in emitted_texts(earlier.words, earlier.input_texts):
                analyze_text(text, reader_call.derive(nesting=reader_call.nesting + 1, segment=None))
    if "database" in consumers:
        check_sql(upstream["database"], members[consumers["database"][0]][2])
    if "network" in consumers:
        check_secrets(upstream["network"])


def analyze_text(text, call):
    if call.nesting > MAX_NESTING:
        raise Blocked("commands nest too deeply to check")
    spend_budget(call, 1, len(text))
    if is_fork_bomb(text):
        raise Blocked("potential fork bomb or endless background loop")
    segments = CommandParser(text).parse()
    pipeline_sizes = {}
    for segment in segments:
        pipeline_sizes[segment.pipeline] = pipeline_sizes.get(segment.pipeline, 0) + 1
    is_background = [False] * (len(segments) + 1)
    for index in range(len(segments) - 1, -1, -1):
        terminator = segments[index].terminator
        is_background[index] = terminator == "&" or (terminator in AND_OR_JOINERS and is_background[index + 1])
    states = [DirectoryState((call.cwd,))]
    bindings = BindingState(None if call.nesting else settled_names(segments, call.command_text))
    pipelines = {}
    for index, segment in enumerate(segments):
        del states[segment.depth + 1:]
        while len(states) <= segment.depth:
            states.append(DirectoryState(states[-1].directories))
        if segment.reset_from is not None:
            for depth in range(max(segment.reset_from, 1), segment.depth + 1):
                states[depth] = DirectoryState(states[depth - 1].directories)
        state = states[segment.depth]
        if len(state.directories) > MAX_DIRECTORY_CANDIDATES:
            raise Blocked("too many directory changes that may fail to check")
        commands = []
        words, write_targets = segment.words, segment.write_targets
        if not segment.has_literal_dollar:
            words, write_targets = [list(map(bindings.expand, group)) for group in (words, write_targets)]
        for position, directory in enumerate(state.directories):
            spend_budget(call, 0, 1)
            local = call.derive(cwd=directory, segment=segment, from_stdin=False, placeholders=None, fresh_names=bindings.fresh_names)
            for nested_text in segment.nested_texts:
                analyze_text(nested_text, local.derive(nesting=call.nesting + 1, segment=None))
            for target in write_targets:
                check_write_target(target, local)
            command = analyze_words(words, local)
            commands.append(command)
            pipelines.setdefault((segment.stream, position), []).append((segment, command, local))
        is_subshell = pipeline_sizes[segment.pipeline] > 1 or is_background[index]
        command = [] if is_subshell else commands[0]
        state.advance(command, segment.terminator, call.is_cdpath_set, not segment.write_targets)
        bindings.advance(segment, is_subshell)
    for members in pipelines.values():
        check_pipeline(members)


def load_protected_dirs():
    entries = list(DEFAULT_PROTECTED_HOME_PATHS) + os.environ.get(EXTRA_PROTECTED_VARIABLE, "").split(":")
    directories = []
    for entry in filter(None, (entry.strip() for entry in entries)):
        expanded = HOME + entry[1:] if entry == "~" or entry.startswith("~/") else entry
        directories.append(os.path.normpath(os.path.join(HOME, expanded)))
    return [directory for directory in directories if directory != HOME]


def evaluate(raw):
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        return "hook input is not a JSON object"
    tool_name = payload.get("tool_name")
    if tool_name is not None and tool_name != "Bash":
        return ""
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("command"), str):
        return "hook input has no Bash command"
    if len(tool_input["command"]) > MAX_COMMAND_LENGTH:
        return f"the command is longer than {MAX_COMMAND_LENGTH} characters, too long to check"
    cwd = payload.get("cwd")
    working_dir = os.path.normpath(cwd) if isinstance(cwd, str) and os.path.isabs(cwd) else None
    is_cdpath_set = bool(os.environ.get("CDPATH")) or "CDPATH" in tool_input["command"]
    call = Call(
        working_dir, load_protected_dirs(), working_dir, 0, None, is_cdpath_set=is_cdpath_set,
        budget=[MAX_SEGMENT_ANALYSES, MAX_PARSED_CHARACTERS], command_text=tool_input["command"],
    )
    try:
        analyze_text(tool_input["command"], call)
    except Blocked as blocked:
        return str(blocked)
    except ParseError as error:
        return f"the command could not be parsed ({error})"
    return ""


def main():
    try:
        reason = evaluate(sys.stdin.buffer.read())
    except Exception as error:
        reason = f"the safety hook failed with {type(error).__name__}, so it blocks by default"
    if not reason:
        sys.exit(ALLOW_EXIT)
    message = f"BLOCKED: {reason}. Please run it manually if it is intended.\n"
    sys.stderr.buffer.write(message.encode("utf-8", "backslashreplace"))
    sys.exit(BLOCK_EXIT)


if __name__ == "__main__":
    main()
