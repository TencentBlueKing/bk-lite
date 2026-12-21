"""只读 Shell 草稿中可能打开文件写入的重定向。这里只检查重定向操作符。"""

import re

_FILE_REDIRECT = "只读预检中有可能写文件的重定向。请将输出送到标准输出；表示箭头等文字时加引号，再提交同一目标的只读草稿。"
_HEREDOC = "这份只读预检含有 here-doc 和大于号，无法核实重定向范围。请改用加引号的参数，再提交同一目标的只读草稿。"

_SINGLE_QUOTE = re.compile(r"""\$'(?:\\[\s\S]|[^'\\])*'|'[^']*'""")
_END_WORD = r"(?=$|[ \t\n;&|<>()])"
_NULL = re.compile(r"""(?:>>|>\||>|<>)\s*(?:/dev/null|'/dev/null'|"/dev/null")""" + _END_WORD)
_DUP = re.compile(r""">&[ \t]*(?:[0-9]+-?|-|/dev/null|'/dev/null'|"/dev/null")""" + _END_WORD)


def probe_file_redirect_issue(script):
    if ">" not in script:
        return ""
    # 栈保留命令替换两侧各自的引号上下文，例如 "literal > $(cmd 2>log)"。
    closing = [None]
    boundary = True
    i = 0
    while i < len(script):
        c = script[i]
        if c == "\\":
            if script[i + 1 : i + 2] != "\n":
                boundary = False
            i += 2
            continue
        if c == closing[-1]:
            closing.pop()
        elif script.startswith("$(", i):
            closing.append(")")
            boundary = True
            i += 2
            continue
        elif c == "`":
            closing.append(c)
            boundary = True
            i += 1
            continue
        elif closing[-1] == '"':
            pass
        elif match := _SINGLE_QUOTE.match(script, i):
            i = match.end()
            boundary = False
            continue
        elif c == '"':
            closing.append(c)
        elif c == "(":
            closing.append(")")
        elif c == "#" and boundary:
            newline = script.find("\n", i)
            i = len(script) if newline < 0 else newline
            continue
        elif script.startswith("<<<", i):
            i += 3
            boundary = True
            continue
        elif script.startswith("<<", i):
            return _HEREDOC
        elif c == ">" or script.startswith("<>", i):
            allowed = _NULL.match(script, i) or _DUP.match(script, i)
            if allowed is None:
                return _FILE_REDIRECT
            i = allowed.end()
            boundary = False
            continue
        boundary = c in " \t\n;&|<>(" and closing[-1] != '"'
        i += 1
    return ""
