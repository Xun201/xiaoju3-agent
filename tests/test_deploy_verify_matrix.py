"""#374 断言矩阵锚（批87 巡航 tick5）。

锁：--verify 入口/L0-L2 三层结构/部署末尾自动闸/失败回滚接线。
纯静态+离线形态锚，绝不真连云端（真实连云=部署动作，须授权）。
"""
import ast
import io
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT_ROOT, "_dev", "relay", "deploy_cloud.py")


def _src():
    with open(SRC, encoding="utf-8") as f:
        return f.read()


class DeployVerifyMatrixAnchors(unittest.TestCase):
    """#374 断言矩阵（L0/L1/L2×--verify）静态结构锚。"""

    def setUp(self):
        self.src = _src()
        self.tree = ast.parse(self.src)

    def _func(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        return None

    def test_verify_matrix_exists_with_three_layers(self):
        """verify_matrix 函数在位：L0 SSH/L1 健康/L2 capabilities 三层。"""
        fn = self._func("verify_matrix")
        self.assertIsNotNone(fn, "verify_matrix 缺失")
        body = ast.get_source_segment(self.src, fn)
        self.assertIn("L0", body)
        self.assertIn("L1", body)
        self.assertIn("L2", body)
        self.assertIn("capabilities", body)
        self.assertIn("protocol_version", body)

    def test_verify_flag_entry(self):
        """--verify 独立入口：sys.exit(0/1) 按断言结果。"""
        self.assertIn('"--verify" in sys.argv', self.src)
        m = [n for n in ast.walk(self.tree)
             if isinstance(n, ast.If) and '"--verify" in sys.argv'
             in ast.get_source_segment(self.src, n.test)]
        self.assertTrue(m, "--verify 分支缺失")

    def test_deploy_main_wires_matrix_gate(self):
        """部署主流程末尾自动跑矩阵：失败=rollback+exit。"""
        fn = self._func("main")
        self.assertIsNotNone(fn)
        body = ast.get_source_segment(self.src, fn)
        self.assertIn("verify_matrix()", body)
        self.assertIn("rollback(ts)", body)
        # 顺序：verify 在回滚变量已就绪的 main 末段
        self.assertLess(body.index("verify_matrix()"),
                        body.rindex("rollback(ts)"))

    def test_dual_shape_tolerant_l2(self):
        """L2 三键容忍（devices|capabilities|data）——服务端演进不误杀。"""
        self.assertIn('for k in ("devices", "capabilities", "data")',
                      self.src)

    def test_l1_health_parsed_locally_not_by_remote_grep(self):
        """批172 回归：健康帧禁止在远端 shell grep（PowerShell 吃引号→必挂）。

        2026-11-19 实锤：远端收到 `grep -q "ok": true` 变成两个参数，
        每次都 `grep: true: No such file or directory`；手工 curl 0.5s 回 ok，
        --verify 却 100% 失败，部署还会因此误回滚。
        """
        fn = self._func("verify_matrix")
        body = ast.get_source_segment(self.src, fn)
        self.assertIn("_wait_health()", body)
        helper = self._func("_wait_health")
        self.assertIsNotNone(helper, "_wait_health 缺失")
        hbody = ast.get_source_segment(self.src, helper)
        self.assertIn("json.loads", hbody, "健康帧未在本机解析 JSON")
        self.assertIn("/health", hbody)
        # 只看真正下发的远端命令串（跳过 docstring），里面不许再有 grep
        doc = helper.body[0].value if (helper.body
                                       and isinstance(helper.body[0], ast.Expr)
                                       and isinstance(helper.body[0].value,
                                                      ast.Constant)) else None
        checked = 0
        for node in ast.walk(helper):
            if node is doc or not isinstance(node, ast.Constant):
                continue
            if not isinstance(node.value, str) or "curl" not in node.value:
                continue
            checked += 1
            self.assertNotIn("grep", node.value,
                             "健康帧仍用远端 grep 判定，跨 shell 转义必挂")
        self.assertGreaterEqual(checked, 1, "未找到 /health 的 curl 命令串")


if __name__ == "__main__":
    unittest.main()
