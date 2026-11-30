"""受控 Python 定量计算与数据分析沙箱（AST 白名单校验 + 独立子进程 + 超时与输出限制）。"""
from __future__ import annotations

import ast
import asyncio
import json
import sys
from typing import Any

ALLOWED_MODULES = frozenset(
    {
        "math",
        "statistics",
        "datetime",
        "decimal",
        "fractions",
        "collections",
        "itertools",
        "functools",
        "json",
        "re",
        "random",
    }
)

BLOCKED_CALLS = frozenset(
    {
        "open",
        "exec",
        "eval",
        "compile",
        "__import__",
        "input",
        "breakpoint",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "dir",
    }
)

BLOCKED_ATTRS = frozenset(
    {
        "__subclasses__",
        "__bases__",
        "__mro__",
        "__globals__",
        "__builtins__",
        "__code__",
        "__closure__",
        "__import__",
        "__class__",
    }
)


def validate_python_code(code: str) -> None:
    clean = (code or "").strip()
    if not clean:
        raise ValueError("Python 代码不能为空")
    if len(clean) > 6000:
        raise ValueError("代码长度超出限制（最多 6000 字符）")
    try:
        tree = ast.parse(clean, mode="exec")
    except SyntaxError as exc:
        raise ValueError(f"语法错误：{exc.msg} (第 {exc.lineno} 行)") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in ALLOWED_MODULES:
                    raise ValueError(f"沙箱不允许导入模块：{root_mod}")
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod not in ALLOWED_MODULES:
                raise ValueError(f"沙箱不允许导入模块：{root_mod}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALLS:
                raise ValueError(f"沙箱禁止调用：{node.func.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_ATTRS or node.attr.startswith("__"):
                raise ValueError(f"沙箱禁止访问属性：{node.attr}")
        elif isinstance(node, ast.Name):
            if node.id in BLOCKED_CALLS:
                raise ValueError(f"沙箱禁止引用：{node.id}")


_RUNNER_BOOTSTRAP = r"""
import builtins, json, sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
except Exception:
    pass

ALLOWED_MODS = {
    "math", "statistics", "datetime", "decimal", "fractions",
    "collections", "itertools", "functools", "json", "re", "random",
}
SAFE_BUILTINS_NAMES = (
    "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter",
    "float", "format", "frozenset", "int", "isinstance", "len", "list",
    "map", "max", "min", "pow", "print", "range", "reversed", "round",
    "set", "slice", "sorted", "str", "sum", "tuple", "zip",
)
real_import = builtins.__import__
def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level != 0 or name.split(".")[0] not in ALLOWED_MODS:
        raise ImportError(f"blocked module: {name}")
    return real_import(name, globals, locals, fromlist, level)

safe_builtins = {k: getattr(builtins, k) for k in SAFE_BUILTINS_NAMES}
safe_builtins["__import__"] = safe_import

payload = json.loads(sys.stdin.read())
env = {"__builtins__": safe_builtins, "data": payload.get("data")}
exec(compile(payload["code"], "<sandbox>", "exec"), env, env)
if "result" in env:
    print("__RESULT_JSON__:" + json.dumps(env["result"], ensure_ascii=False, default=str))
"""


async def run_python_analysis(
    code: str,
    data: Any = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """在独立受控子进程中执行数据分析脚本并返回 stdout 与可选 result 变量。"""
    validate_python_code(code)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-c",
        _RUNNER_BOOTSTRAP,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    payload = json.dumps({"code": code, "data": data}, ensure_ascii=False).encode("utf-8")
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(payload), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise ValueError("沙箱计算超时（超过 8 秒），请简化计算逻辑")

    stdout = stdout_b.decode("utf-8", errors="replace")[:8000]
    stderr = stderr_b.decode("utf-8", errors="replace")[:2000]
    if proc.returncode != 0:
        return {"ok": False, "error": stderr.strip() or "脚本执行失败", "stdout": stdout.strip()}

    parsed_result = None
    out_lines = []
    for line in stdout.splitlines():
        if line.startswith("__RESULT_JSON__:"):
            try:
                parsed_result = json.loads(line[len("__RESULT_JSON__:") :])
            except ValueError:
                out_lines.append(line)
        else:
            out_lines.append(line)

    return {
        "ok": True,
        "stdout": "\n".join(out_lines).strip(),
        "result": parsed_result,
    }
