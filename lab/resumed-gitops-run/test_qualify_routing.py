import ast
import csv
import io
import unittest
from pathlib import Path


SOURCE = Path(__file__).with_name("qualify-routing.py")


def embedded_functions():
    outer = ast.parse(SOURCE.read_text(encoding="utf-8"))
    embedded = next(
        node.value.value
        for node in outer.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "s" for target in node.targets)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )
    inner = ast.parse(embedded)
    names = {"server_states", "set_state"}
    functions = [node for node in inner.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if {node.name for node in functions} != names:
        raise AssertionError("embedded routing helpers were not found")
    module = ast.Module(body=functions, type_ignores=[])
    namespace = {"csv": csv, "io": io}
    exec(compile(module, str(SOURCE), "exec"), namespace)
    return namespace


def stats_for(rows):
    lines = ["# pxname,svname,status"]
    lines.extend(",".join(("lab-api-backends", name, status)) for name, status in rows)
    return "\n".join(lines) + "\n"


class EmbeddedRoutingHelperTests(unittest.TestCase):
    def test_server_states_requires_exact_three_backend_names(self):
        helpers = embedded_functions()
        complete = stats_for([("master-0", "UP"), ("master-1", "MAINT (resolution)") , ("master-2", "UP")])
        self.assertEqual(
            helpers["server_states"](complete),
            {"master-0": "UP", "master-1": "MAINT (resolution)", "master-2": "UP"},
        )
        incomplete = stats_for([("master-0", "UP"), ("master-1", "UP")])
        with self.assertRaises(AssertionError):
            helpers["server_states"](incomplete)

    def test_set_state_rejects_nonempty_haproxy_error_reply(self):
        helpers = embedded_functions()
        helpers["admin"] = lambda _cmd: "No such server.\n"
        with self.assertRaises(AssertionError):
            helpers["set_state"](1, "maint")

    def test_empty_set_state_reply_and_actual_backend_states_are_accepted(self):
        commands = []
        helpers = embedded_functions()
        helpers["admin"] = lambda command: commands.append(command) or ""
        helpers["set_state"](1, "maint")
        self.assertEqual(commands, ["set server lab-api-backends/master-1 state maint"])
        selected = helpers["server_states"](
            stats_for([("master-0", "MAINT (resolution)"), ("master-1", "UP"), ("master-2", "MAINT (resolution)")])
        )
        self.assertEqual(selected, {"master-0": "MAINT (resolution)", "master-1": "UP", "master-2": "MAINT (resolution)"})


if __name__ == "__main__":
    unittest.main()
