"""只读预检的明确敏感读取和内嵌程序校验。"""

import os
import posixpath
import re
import subprocess
import time
from dataclasses import dataclass

_SHELL_BYTES = 64 * 1024
_AWK_BYTES = 4096
_AWK_TIME = 2
_MAWK = "/usr/bin/mawk"
_DYNAMIC_PATH = "只读预检含无法核实的动态文件路径。请使用固定路径或明确的进程只读状态文件。"
_SENSITIVE_READ = "只读预检涉及进程环境或敏感文件，不能读取、输出或在读取后脱敏。请改用非敏感的状态接口。"
_SENSITIVE_PROCESS = "只读预检不能读取完整进程命令行或环境。请使用进程名、PID、父 PID 或管理器的状态查询。"
_CONFIG_READ = "只读预检不能读取可能包含凭据的完整配置。请查询管理接口或仅检查该路径是否存在。"
_DYNAMIC_CODE = "只读预检含无法核实的动态命令或脚本。请直接写出所需的只读命令。"
_AWK_PROGRAM = "只读预检的 awk 程序必须是内嵌引号中的只读文本。请使用标准 awk，避免外部程序、额外输入和文件重定向。"
_AWK_SYNTAX = "只读预检的内嵌 awk 程序未通过语法校验。请使用标准 awk 表达式和操作块。"
_SED_PROGRAM = "只读预检的 sed 程序必须使用内嵌的只读筛选或替换，不能执行命令或读写额外文件。"

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_ASSIGNMENT = re.compile(rf"({_NAME})=(.*)", re.DOTALL)
_VARIABLE = re.compile(rf"\$\{{({_NAME})\}}|\$({_NAME})")
_EXPANSION = re.compile(rf"\$(?:\{{[^{{}}]*\}}|{_NAME}|[0-9#?@*_$!\-])")
_SECRET_VAR = re.compile(r"\$(?:\{)?[A-Z0-9_]*(?:PASSWORD|PASSWD|TOKEN|SECRET|PRIVATE_KEY|CREDENTIAL|API_KEY)[A-Z0-9_]*", re.I)
_SECRET_PATH = re.compile(
    r"/proc(?:/[^/\s;,|]+)*/(?:environ|mem|fd|fdinfo|root|cwd|map_files)(?=$|[/\s;,|])"
    r"|/proc/(?:kcore|keys|key-users)(?=$|[/\s;,|])"
    r"|/etc/(?:shadow|gshadow|security/opasswd|krb5\.keytab|ssl/private)(?=$|[/\s;,|])"
    r"|/(?:var/)?run/secrets(?=$|[/\s;,|])"
    r"|/(?:\.ssh|\.aws|\.gnupg|\.kube/config|\.docker/config\.json|\.env(?:[.][\w.-]+)?|\.netrc|\.npmrc)(?=$|[/\s;,|])"
)
_PROC_CMDLINE = re.compile(r"/proc(?:/[^/\s;,|]+)*/cmdline(?=$|[/\s;,|])")
_PROC_STAT = re.compile(
    r"/proc/(?:[0-9]+|self|thread-self|\$\$|\$[A-Za-z_][\w]*|\$\{[A-Za-z_][\w]*(?::-[0-9]+)?\}|\$\(…\))/(?:stat|status|comm|cgroup|exe)"
)
_CONFIG_FILE = re.compile(r"(?:\.(?:conf|cfg|ini|properties|env|toml)|/etc/[^\n]+\.(?:json|yaml|yml))$", re.I)
_PS_ARGS = re.compile(r"(?:^|[=,\s])(?:args|cmd|command|environment|environ)(?=$|[=,\s])", re.I)
_AWK_FORBIDDEN = re.compile(r"\b(?:system|getline|close|ENVIRON|ARGV)\b|@|(?:\bprint(?:f)?\b[^;{}\n]*[>|])")
_AWK_PATTERN = re.compile(r"(?:BEGIN|END|\$[0-9]+|[A-Za-z_][\w]*|/|\(|[0-9!+-]|\{)")
_AWK_LITERAL = re.compile(r'"(?:\\.|[^"\\])*"', re.DOTALL)
_SHELL_OPERATORS = re.compile(r"<<<|<<-?|<>&?|<&|<|&>>?|>>|>\||>&|>|&&|\|\||[;&|()\n]")
_COMMAND_PREFIXES = {"if", "then", "elif", "else", "do", "while", "until", "!", "time", "{"}
_COMMAND_WRAPPERS = {"command", "builtin"}
_UNSAFE_COMMANDS = {
    "eval",
    "source",
    ".",
    "exec",
    "xargs",
    "env",
    "printenv",
    "sudo",
    "su",
    "bash",
    "sh",
    "dash",
    "zsh",
    "fish",
    "perl",
    "ruby",
    "busybox",
    "cd",
    "pushd",
    "popd",
}
_FILE_READERS = {"cat", "head", "tail", "less", "more", "tac", "cut", "sort", "uniq", "strings", "od", "xxd", "hexdump", "wc"}
_REGEX_READERS = {"grep", "egrep", "fgrep"}
_SIMPLE_SEPARATOR = {";", "&&", "||", "&", "|", "\n", "(", ")"}
_REDIRECTS = {"<", "<<", "<<-", "<<<", "<&", "<>", ">", ">>", ">|", ">&", "&>", "&>>"}


@dataclass(frozen=True)
class _Word:
    value: str
    dynamic: bool = False
    operator: bool = False


def _shell_commands(script: str) -> list[list[_Word]]:
    commands = []

    def scan(index, depth):
        if depth > 12:
            raise ValueError
        words, chars = [], []
        quote, dynamic, in_word, groups = "", False, False, 0

        def finish_word():
            nonlocal dynamic, in_word
            if in_word:
                words.append(_Word("".join(chars), dynamic))
                chars.clear()
                dynamic = in_word = False

        while index < len(script):
            char = script[index]
            if quote == "'":
                if char == quote:
                    quote = ""
                else:
                    chars.append(char)
            elif char == "\\" and (not quote or script[index + 1 : index + 2] in ('"', "\\", "$", "`", "\n")):
                index += 1
                if index >= len(script):
                    raise ValueError
                if script[index] != "\n":
                    chars.append(script[index])
                    in_word = True
            elif char == "`" or script.startswith(("$'", "$(("), index):
                raise ValueError
            elif script.startswith("$(", index):
                index = scan(index + 2, depth + 1)
                chars.append("$(…)")
                dynamic = in_word = True
                continue
            elif char == "$" and (match := _EXPANSION.match(script, index)):
                chars.append(match[0])
                dynamic = in_word = True
                index = match.end()
                continue
            elif char == quote:
                quote = ""
            elif not quote and char in "\"'":
                quote = char
                in_word = True
            elif not quote and char == "#" and not in_word:
                newline = script.find("\n", index)
                index = newline if newline >= 0 else len(script)
                continue
            elif not quote and (match := _SHELL_OPERATORS.match(script, index)):
                operator = match[0]
                finish_word()
                if operator == ")" and depth and not groups:
                    if words:
                        commands.append(words)
                    return match.end()
                if operator in _SIMPLE_SEPARATOR:
                    groups += int(operator == "(") - int(operator == ")" and groups > 0)
                    if words:
                        commands.append(words)
                        words = []
                else:
                    words.append(_Word(operator, operator=True))
                index = match.end()
                continue
            elif not quote and char.isspace():
                finish_word()
            else:
                chars.append(char)
                in_word = True
            index += 1
        if depth or quote:
            raise ValueError
        finish_word()
        if words:
            commands.append(words)
        return index

    scan(0, 0)
    return commands


def _literal_assignments(commands):
    values = {}
    for words in commands:
        for word in words:
            if match := _ASSIGNMENT.fullmatch(word.value):
                name, value = match.groups()
                if word.dynamic or name in values and values[name] != value:
                    values[name] = None
                else:
                    values[name] = value
    return values


def _resolved(word, values):
    if not word.dynamic:
        return word.value, False
    value = _VARIABLE.sub(lambda item: values.get(item[1] or item[2]) or item[0], word.value)
    return value, "$" in value


def _path_issue(value, dynamic):
    if value.startswith("/"):
        value = posixpath.normpath("/" + value.lstrip("/"))
    if _SECRET_PATH.search("/" + value.lstrip("/")):
        return _SENSITIVE_READ
    if _PROC_CMDLINE.search(value):
        return _SENSITIVE_PROCESS
    if dynamic and not _PROC_STAT.fullmatch(value):
        return _DYNAMIC_PATH
    if not _PROC_STAT.fullmatch(value) and any(char in value for char in "*?[{"):
        return _DYNAMIC_PATH
    if _CONFIG_FILE.search(value):
        return _CONFIG_READ
    return None


def _command_words(words, values):
    arguments = []
    for index, word in enumerate(words):
        if word.operator:
            if word.value in {"<<", "<<-", "<&", "<>"}:
                return [], _DYNAMIC_PATH
            if word.value == "<" and (index + 1 == len(words) or (issue := _path_issue(*_resolved(words[index + 1], values)))):
                return [], issue if index + 1 < len(words) else _DYNAMIC_PATH
        elif index == 0 or not words[index - 1].operator:
            if not (word.value.isdecimal() and index + 1 < len(words) and words[index + 1].operator):
                arguments.append(word)
    while arguments and (arguments[0].value in _COMMAND_PREFIXES or _ASSIGNMENT.fullmatch(arguments[0].value)):
        arguments = arguments[1:]
    return arguments, None


def _awk_args(args):
    index = 0
    while index < len(args) and args[index].value.startswith("-"):
        flag = args[index]
        index += 1
        if flag.value == "--":
            break
        if flag.value in {"-F", "-v"} and not flag.dynamic:
            index += 1
        elif flag.dynamic or not flag.value.startswith(("-F", "-v")):
            return None, []
    return (args[index], args[index + 1 :]) if index < len(args) else (None, [])


def _sed_args(args):
    programs = []
    while args and args[0].value.startswith("-"):
        flag, args = args[0], args[1:]
        if flag.dynamic or flag.value in {"-f", "--file", "-i", "--in-place"}:
            return [], []
        if flag.value == "--":
            break
        if flag.value in {"-e", "--expression"} and args:
            programs.append(args[0])
            args = args[1:]
        elif not re.fullmatch(r"-[nEr]+|--quiet|--silent|--regexp-extended", flag.value):
            return [], []
    if not programs and args:
        programs, args = args[:1], args[1:]
    return programs, args


def _sed_read_only(program: _Word) -> bool:
    if program.dynamic:
        return False
    code = program.value

    def delimited(index, delimiter):
        index += 1
        while index < len(code):
            if code[index] == delimiter:
                return index + 1
            index += 2 if code[index] == "\\" else 1
        return len(code) + 1

    index = 0
    while index < len(code):
        char = code[index]
        if char == "/":
            index = delimited(index, "/")
            if index > len(code):
                return False
        elif char in "0123456789$,;{}! \t\n\r":
            index += 1
        elif char == "s" and index + 1 < len(code):
            delimiter = code[index + 1]
            if delimiter in "\\\n\r" or delimiter.isspace():
                return False
            pattern_end = delimited(index + 1, delimiter)
            index = delimited(pattern_end - 1, delimiter)
            if index > len(code):
                return False
            flags = re.match(r"[gpIMim0-9]*[ \t]*(?=$|[;\n}])", code[index:])
            if not flags:
                return False
            index += flags.end()
        elif char in "pPdDnNqQ=hlgGx" and re.match(r"[ \t]*(?=$|[;\n}])", code[index + 1 :]):
            index += 1
        else:
            return False
    return bool(code.strip())


def _exposes_process_arguments(command, args):
    if command == "pgrep":
        return any(arg.value == "--list-full" or (re.fullmatch(r"-[a-zA-Z]+", arg.value) and "a" in arg.value) for arg in args)
    return command == "ps" and any(
        _PS_ARGS.search(arg.value)
        or re.fullmatch(r"[auxew]+", arg.value)
        or (re.fullmatch(r"-[A-Za-z]+", arg.value) and any(flag in {"f", "F"} for flag in arg.value[1:].split("o", 1)[0]))
        for arg in args
    )


def _awk_issue(program, deadline):
    if not program or program.dynamic or len(program.value) > _AWK_BYTES or len(program.value.encode("utf-8", "replace")) > _AWK_BYTES:
        return _AWK_PROGRAM
    code = _AWK_LITERAL.sub(" ", program.value.replace("\\\n", " "))
    if _AWK_FORBIDDEN.search(code):
        return _AWK_PROGRAM
    if not os.path.isfile(_MAWK):
        # 只认可本地无编译器时可静态判断的简单 POSIX 写法。
        return _fallback_awk_issue(program.value, code)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "只读预检的 awk 语法校验超时。"
    try:
        result = subprocess.run(
            (_MAWK, "-W", "dump", "--", program.value),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"LC_ALL": "C"},
            timeout=remaining,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "只读预检的 awk 语法校验超时。"
    except (OSError, ValueError):
        return "只读预检的 awk 语法校验无法启动。"
    return _AWK_SYNTAX if result.returncode else None


def _fallback_awk_issue(program, code):
    if not _AWK_PATTERN.match(program.lstrip()):
        return _AWK_SYNTAX
    stack = []
    for char in code:
        if char in "({[":
            stack.append(char)
        elif char in ")}]" and (not stack or stack.pop() != {"}": "{", ")": "(", "]": "["}[char]):
            return _AWK_SYNTAX
    if stack:
        return _AWK_SYNTAX
    if re.fullmatch(
        r"(?:BEGIN\s*|END\s*|/[^/\n]+/\s*)?\{\s*"
        r"(?:print(?:\s+(?:[$][0-9]+|[0-9]+|[\w]+|\"[^\"]*\")(?:\s*,\s*[$][0-9]+)*)?\s*;?\s*)"
        r"(?:exit(?:\s+[0-9]+)?\s*;?\s*)?\}",
        program.strip(),
    ):
        return None
    return "当前环境无法验证此 awk 写法。请使用简单的 POSIX awk 操作块。"


def _read_only_file_args_issue(command, args, values, deadline):
    if command in {"awk", "mawk", "gawk", "nawk"}:
        program, args = _awk_args(args)
        if issue := _awk_issue(program, deadline):
            return issue
    elif command in _REGEX_READERS:
        if any(arg.value in {"-f", "--file"} or arg.value.startswith(("-f", "--file=")) for arg in args):
            return _DYNAMIC_CODE
        patterns_or_files = [arg for arg in args if not arg.value.startswith("-")]
        if patterns_or_files and patterns_or_files[0].dynamic:
            return _DYNAMIC_CODE
        args = patterns_or_files[1:]
    elif command == "sed":
        programs, args = _sed_args(args)
        if not programs or not all(_sed_read_only(program) for program in programs):
            return _SED_PROGRAM
    elif command not in _FILE_READERS:
        return None
    for arg in args:
        if issue := _path_issue(*_resolved(arg, values)):
            return issue
    return None


def validate_read_only_probe(script: str) -> str | None:
    """检查可静态核实的敏感路径和内嵌 awk，既不打开输入路径也不运行草稿。"""
    if not isinstance(script, str) or len(script) > _SHELL_BYTES or len(script.encode("utf-8", "replace")) > _SHELL_BYTES or "\0" in script:
        return _DYNAMIC_CODE
    try:
        commands = _shell_commands(script)
    except ValueError:
        return _DYNAMIC_CODE
    values = _literal_assignments(commands)
    deadline = time.monotonic() + _AWK_TIME
    for words in commands:
        for word in words:
            resolved, _ = _resolved(word, values)
            if (word.dynamic and _SECRET_VAR.search(word.value)) or _SECRET_PATH.search(resolved):
                return _SENSITIVE_READ
            if _PROC_CMDLINE.search(resolved):
                return _SENSITIVE_PROCESS
        args, issue = _command_words(words, values)
        if issue:
            return issue
        if not args:
            continue
        command, dynamic = _resolved(args[0], values)
        command = command.rsplit("/", 1)[-1]
        args = args[1:]
        if command in _COMMAND_WRAPPERS:
            if not args or args[0].value in {"-v", "-V"}:
                continue
            if args[0].value == "--":
                args = args[1:]
            if not args:
                return _DYNAMIC_CODE
            command, dynamic = _resolved(args[0], values)
            command, args = command.rsplit("/", 1)[-1], args[1:]
        if dynamic or command in _UNSAFE_COMMANDS or re.fullmatch(r"(?:python[\d.]*|node|nodejs)", command):
            return _DYNAMIC_CODE
        if (command == "set" and not args) or (
            command in {"export", "declare", "typeset", "readonly"} and (not args or any(arg.value == "-p" for arg in args))
        ):
            return _SENSITIVE_READ
        if _exposes_process_arguments(command, args):
            return _SENSITIVE_PROCESS
        if issue := _read_only_file_args_issue(command, args, values, deadline):
            return issue
    return None
