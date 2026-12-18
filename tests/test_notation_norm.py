r"""分段函数 cases 与数集粗体的结构归一（2026-12-07 用户拍板）。

覆盖四层：

1. 纯函数 notation_norm：正例、拆不动的反例、幂等、段外不碰；
2. 数集只认 R/N/Z/Q/C，且后面不是字母/数字——\mathbf{v}、\mathbf{A}、
   \mathbb{P} 等一律不许误伤；
3. 宿主入口 normalize_latex / clean_for_write / latex_norm.clean
   同一个结果（写库、清洗、查重前归一都走这一条）；
4. 待审池里的真题：3 道分段函数 + 3 道数集，原样输入、断言输出形态。

运行：.venv/Scripts/python.exe -m unittest tests.test_notation_norm
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from app.core.content import latex_compare, latex_norm, notation_norm, question_text
from app.core.content.question_parser import clean_dirty_latex, normalize_latex, sanity_check


class NumberSetTest(unittest.TestCase):
    r"""\mathbb{X} → \mathbf{X}，只认五个数集字母。"""

    def test_01_five_letters_are_converted(self) -> None:
        for letter in notation_norm.NUMBER_SET_LETTERS:
            source = r"$x\in\mathbb{%s}$" % letter
            self.assertEqual(notation_norm.normalize(source),
                             r"$x\in\mathbf{%s}$" % letter, source)

    def test_02_boundaries_after_the_symbol(self) -> None:
        r"""数集后面跟幂、下标、集合运算、标点、空白都照样收敛。"""
        pairs = (
            (r"$\mathbb{R}^{2}$", r"$\mathbf{R}^{2}$"),
            (r"$\mathbb{R}_{>0}$", r"$\mathbf{R}_{>0}$"),
            (r"$\mathbb{R}\setminus\{0\}$", r"$\mathbf{R}\setminus\{0\}$"),
            (r"$\mathbb{R}$", r"$\mathbf{R}$"),
            (r"$\mathbb{R}，$", r"$\mathbf{R}，$"),
            (r"$\mathbb{R}$ 与 $\mathbb{N}$", r"$\mathbf{R}$ 与 $\mathbf{N}$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_03_counter_examples_are_untouched(self) -> None:
        r"""向量、矩阵、概率字母、并置变量、段外裸命令都不许动。"""
        sources = (
            r"$\mathbf{v}$",
            r"$\mathbf{A}$",
            r"$\mathbf{x}$",
            r"$\mathbb{P}$",
            r"$\mathbb{RR}$",
            r"$\mathbb{R}x$",
            r"$\text{\mathbb{R}}$",
            r"正文 \mathbb{R} 不碰",
            r"$\mathbf{R}$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_04_idempotent(self) -> None:
        once = notation_norm.normalize(r"$U=\mathbb{R}\cup\mathbb{Q}$")
        self.assertEqual(notation_norm.normalize(once), once)
        self.assertEqual(once, r"$U=\mathbf{R}\cup\mathbf{Q}$")


class CasesTest(unittest.TestCase):
    r"""\left\{\begin{aligned} 家族 → \begin{cases}，拆不动就原样。"""

    def test_01_user_sample(self) -> None:
        source = (r"$f(x)=\left\{\begin{aligned}2x+1,x\leq2\\ "
                  r"f(x-1),x>2\end{aligned}\right.$")
        self.assertEqual(
            notation_norm.normalize(source),
            r"$f(x)=\begin{cases}2x+1, & x\leq2 \\ f(x-1), & x>2\end{cases}$",
        )

    def test_02_real_pool_variants_convert(self) -> None:
        r"""真实待审池的三种长相连同 \right$ 的坏右定界一起收。"""
        samples = (
            (r"$\left\{\begin{aligned}x^{2}+1,x&<1\\ 2x,x&\geqslant1\end{aligned}\right$",
             r"$\begin{cases}x^{2}+1, & x<1 \\ 2x, & x\geqslant1\end{cases}$"),
            (r"$\left\{\begin{aligned}-2<2m<1\\ -2<m+1<1\end{aligned}\right.\Rightarrow-1<m<0$",
             r"$\begin{cases}-2<2m<1 \\ -2<m+1<1\end{cases}\Rightarrow-1<m<0$"),
            (r"$\left\{ \begin{array}{l}(3x+1)(4x-1) \leqslant 0 \\ 3x+1 \ne 0 \end{array} \right.$",
             r"$\begin{cases}(3x+1)(4x-1) \leqslant 0 \\ 3x+1 \ne 0\end{cases}$"),
        )
        for source, expected in samples:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_03_unconvertible_family_is_kept(self) -> None:
        r"""拆不干净就不猜：右定界不是 \right.、一行两个 &、嵌套环境、空边。"""
        sources = (
            r"$\left\{\begin{aligned}a\\b\end{aligned}\right\}$",
            r"$\left\{\begin{aligned}a\\b\end{aligned}$",
            r"$\left\{\begin{aligned}a,&b,&c\end{aligned}\right.$",
            r"$\left\{\begin{aligned}\begin{matrix}a\end{matrix}\end{aligned}\right.$",
            r"$\left\{\begin{aligned},x>0\end{aligned}\right.$",
            r"$\left\{\begin{aligned}a,\end{aligned}\right.$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_04_existing_cases_and_prose_are_untouched(self) -> None:
        source = r"$\begin{cases}a, & x>0 \\ b, & x\le 0\end{cases}$"
        self.assertEqual(notation_norm.normalize(source), source)
        prose = r"正文 \left\{\begin{aligned}a\\b\end{aligned}\right. 不碰"
        self.assertEqual(notation_norm.normalize(prose), prose)

    def test_04b_coordinate_commas_are_not_split(self) -> None:
        r"""坐标 (1,2)、区间 [0,1] 里的逗号不是「取值, 条件」分隔符。"""
        source = r"$\left\{\begin{aligned}(1,2)\\ (3,4)\end{aligned}\right.$"
        out = notation_norm.normalize(source)
        self.assertIn("(1,2)", out)
        self.assertIn("(3,4)", out)
        self.assertNotIn("(1, & 2)", out)

    def test_04c_text_group_is_untouched(self) -> None:
        r"""\text{} 里的 cases 家族也不许动：文字组一个字都不改。"""
        source = r"$\text{\left\{\begin{aligned}a\\b\end{aligned}\right.}$"
        self.assertEqual(notation_norm.normalize(source), source)

    def test_05_idempotent(self) -> None:
        source = (r"$f(x)=\left\{\begin{aligned}2x+1,x\leq2\\ "
                  r"f(x-1),x>2\end{aligned}\right.$")
        once = notation_norm.normalize(source)
        self.assertEqual(notation_norm.normalize(once), once)
        self.assertEqual(notation_norm.normalize(once).count(r"\begin{cases}"), 1)


class HostEntryTest(unittest.TestCase):
    """宿主四个入口同一个结果；整机字典库指到临时目录，不碰开发机真库。"""

    SOURCE = (r"已知 $x\in\mathbb{R}$，且 $f(x)=\left\{\begin{aligned}"
              r"2x+1,x\leq2\\ f(x-1),x>2\end{aligned}\right.$")

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self._old = os.environ.get("JZO_DATA_DIR")
        os.environ["JZO_DATA_DIR"] = str(self.data)

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def test_01_all_entries_converge(self) -> None:
        expected = (r"已知 $x\in\mathbf{R}$，且 $f(x)=\begin{cases}"
                    r"2x+1, & x\leqslant2 \\ f(x-1), & x\gt2\end{cases}$")
        self.assertEqual(normalize_latex(self.SOURCE), expected)
        self.assertEqual(clean_dirty_latex(self.SOURCE)["text"], expected)
        self.assertEqual(latex_norm.clean(self.SOURCE)["text"], expected)
        # 真实链路的顺序是 normalize_latex 之后再进识别出口；识别出口只补
        # 结构（cases/数集），不重复跑命令级别名。
        self.assertEqual(
            question_text.clean_recognized_text(normalize_latex(self.SOURCE))["text"],
            expected)

    def test_02_rules_are_reported(self) -> None:
        written = latex_norm.clean(self.SOURCE)
        self.assertIn("cases", written["rules"])
        self.assertIn("number_set", written["rules"])
        compared = latex_compare.normalize_for_compare(self.SOURCE)
        self.assertIn("cases", compared["rules"])
        self.assertIn("number_set", compared["rules"])

    def test_03_write_keeps_canonical_forms(self) -> None:
        written = latex_norm.clean(self.SOURCE)["text"]
        self.assertEqual(latex_norm.clean(written)["text"], written)
        self.assertNotIn(r"\mathbb{", written)
        self.assertNotIn(r"\begin{aligned}", written)

    def test_04_compare_collapses_old_and_new_forms(self) -> None:
        r"""新旧写法撞同一指纹：清零空体/收起 aligned 之后再比。"""
        new = (r"已知 $x\in\mathbf{R}$，且 $f(x)=\begin{cases}2x+1, & x\leqslant2 \\ "
               r"f(x-1), & x>2\end{cases}$")
        self.assertEqual(latex_compare.normalize_for_compare(self.SOURCE)["text"],
                         latex_compare.normalize_for_compare(new)["text"])


class RealPoolRegressionTest(unittest.TestCase):
    """待审池真题（原样搬运，不读用户库）：3 道分段函数 + 3 道数集。"""

    PIECEWISE = (
        (
            "p_27587af09f8d736e6ab48f68",
            r"已知函数 $f(x)=\left\{\begin{aligned}x^{2}+1,x&<1\\ "
            r"2x,x&\geqslant1\end{aligned}\right$。 ，若 $f(a)=10$ ，则实数 a 的值是\paren",
        ),
        (
            "p_36db4f1c7a7324d95fd68871",
            r"由 $\left\{ \begin{array}{l}(3x+1)(4x-1) \leqslant 0 \\ "
            r"3x+1 \ne 0 \end{array} \right.$ ，可得 $-\dfrac{1}{3} < x \leqslant \dfrac{1}{4}$",
        ),
        (
            "p_ea45c8b7c6ddb7665624d015",
            r"所以 $\left\{\begin{aligned}-2<2m<1\\ -2<m+1<1\end{aligned}\right."
            r"\Rightarrow-1<m<0$",
        ),
    )

    NUMBER_SETS = (
        (
            "p_98eb524645759ccafc5156de",
            r"若全集 $U = \mathbb{R}$ ，集合 $A = \{0,1,2,3,4,5,6\}$ ，"
            r"$B = \{x \mid x < 3\}$ ，则图中阴影部分表示的集合为\paren",
        ),
        (
            "p_d0da126b39f65ca12242806a",
            r"用 $C(A)$ 表示非空集合 $\mathbf{A}$ 中元素的个数，已知 "
            r"$B=\{x\in\mathbb{R}\mid(x^{2}+ax)(x^{2}+ax+1)=0\}$ ，则结论正确的是\paren",
        ),
        (
            "p_07d0a2729cda49e064bd3f84",
            r"设命题 $p: \forall x \in \mathbb{R}$ ，不等式 $mx^{2} + mx + "
            r"\dfrac{1}{2} > 0$ 恒成立",
        ),
    )

    def test_01_three_piecewise_questions_become_cases(self) -> None:
        for qid, source in self.PIECEWISE:
            with self.subTest(qid=qid):
                out = normalize_latex(source)
                self.assertIn(r"\begin{cases}", out, qid)
                self.assertNotIn(r"\begin{aligned}", out, qid)
                self.assertNotIn(r"\begin{array}", out, qid)
                self.assertNotIn(r"\left\{\begin", out, qid)

    def test_02_three_number_set_questions_become_mathbf(self) -> None:
        for qid, source in self.NUMBER_SETS:
            with self.subTest(qid=qid):
                out = normalize_latex(source)
                self.assertNotIn(r"\mathbb{", out, qid)
                self.assertIn(r"\mathbf{", out, qid)

    def test_03_vector_in_real_question_is_not_touched(self) -> None:
        r"""p_d0da 同一题里既有数集 \mathbb{R}，又有向量/集合名 \mathbf{A}。"""
        _, source = self.NUMBER_SETS[1]
        out = normalize_latex(source)
        self.assertIn(r"\mathbf{A}", out)
        self.assertIn(r"\mathbf{R}", out)
        self.assertNotIn(r"\mathbb{", out)

class ComplementTest(unittest.TestCase):
    r"""补集 ∁ 的误识收敛：\check/\breve/\tilde{\partial} 与集合语境下的裸 \partial。"""

    CORRECT = r"$\left(\complement_{U} M\right) \cup N$"

    def test_01_user_sample(self) -> None:
        source = r"$\left(\check{\partial}_{U} M\right) \cup N$"
        self.assertEqual(notation_norm.normalize(source), self.CORRECT)

    def test_02_decorated_variants_become_complement(self) -> None:
        r"""check / breve / tilde 的花括号与裸写、带空格、带下标全部收。"""
        pairs = (
            (r"$\check\partial_U B$", r"$\complement_{U} B$"),
            (r"$\breve{\partial}_{U} B$", r"$\complement_{U} B$"),
            (r"$\breve\partial_{\mathrm{R}} B$",
             r"$\complement_{\mathrm{R}} B$"),
            (r"$\tilde{\partial}_{R}B$", r"$\complement_{R}B$"),
            (r"$\tilde {\partial} _ {\mathbf {R}} B$",
             r"$\complement_{\mathbf {R}} B$"),
            (r"$\left(\check{\partial}_{U}M\right)$",
             r"$\left(\complement_{U}M\right)$"),
            (r"$\check{\partial}$", r"$\complement$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_03_bare_partial_in_set_context(self) -> None:
        r"""裸 \partial 只有「单个大写字母下标 + 集合语境 + 接集合操作数」才改。"""
        pairs = (
            (r"$A \cap (\partial_{\mathbf{R}} B)$",
             r"$A \cap (\complement_{\mathbf{R}} B)$"),
            (r"$x \in \partial_{R} B$", r"$x \in \complement_{R} B$"),
            (r"$\partial_U B = \{x \mid x > 0\}$",
             r"$\complement_{U} B = \{x \mid x > 0\}$"),
            # 集合运算在相邻数学段里也要认：$M \cup$ ( $\partial_{U} N$ )
            (r"$M \cup$ ( $\partial_{U} N$ )",
             r"$M \cup$ ( $\complement_{U} N$ )"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_04_counter_examples_are_untouched(self) -> None:
        r"""偏导数一律不动：拿不准的裸 \partial 也原样保留。"""
        sources = (
            r"$\dfrac{\partial f}{\partial x}$",
            r"$\partial_{x} u$",
            r"$\frac{\partial y}{\partial x}$",
            r"$\frac{\partial F}{\partial U}$",
            r"$\left(\dfrac{\partial f}{\partial x}\right)+\left(\dfrac{\partial F}{\partial U}\right)$",
            r"$\partial_{T} S$",
            r"$\partial_{U} N$",
            r"$\text{\check{\partial}}$",
            r"$\check{\partial x}$",
            r"正文 \partial_{U} B 不碰",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_05_idempotent(self) -> None:
        source = r"$\left(\check{\partial}_{U} M\right) \cup N$"
        once = notation_norm.normalize(source)
        self.assertEqual(notation_norm.normalize(once), once)
        self.assertEqual(notation_norm.normalize_complement(once), once)
        self.assertNotIn(r"\partial", once)

    def test_06_scoped_entry_only_touches_complement(self) -> None:
        r"""重洗入口 normalize_complement 不动 cases / 数集。"""
        source = r"$x\in\mathbb{R}$，$\check{\partial}_{U} B$"
        self.assertEqual(
            notation_norm.normalize_complement(source),
            r"$x\in\mathbb{R}$，$\complement_{U} B$")
        piecewise = r"$f(x)=\left\{\begin{aligned}a,x>0\\ b,x\le0\end{aligned}\right.$"
        self.assertEqual(notation_norm.normalize_complement(piecewise), piecewise)

    def test_07_word_letter_variants_become_complement(self) -> None:
        r"""Word 字符设置把 ∁ 渲染成 o/O/Q，MinerU 照读成 \check{\mathrm{o}} 等。"""
        pairs = (
            (r"$\check{\mathrm{o}}_{\mathrm{R}}(A\bigcap B)\bigcap(A\bigcup B)$",
             r"$\complement_{\mathrm{R}}(A\cap B)\cap(A\cup B)$"),
            (r"$\check{\mathrm{o}}_{\mathrm{R}}(A\cup B)$",
             r"$\complement_{\mathrm{R}}(A\cup B)$"),
            (r"$\check{o}_{R}(A\cap B)$",
             r"$\complement_{R}(A\cap B)$"),
            (r"$\check{\mathrm O}_{U} B$", r"$\complement_{U} B$"),
            (r"$\check Q_{R} B$", r"$\complement_{R} B$"),
            (r"$\check{\mathrm{o}}_{\mathbf{R}}(A\cap B)$",
             r"$\complement_{\mathbf{R}}(A\cap B)$"),
            (r"$\check{o}_U B$", r"$\complement_{U} B$"),
            (r"$\breve{\mathrm{o}}_{\mathrm{R}}(A\cap B)$",
             r"$\complement_{\mathrm{R}}(A\cap B)$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_08_word_letter_variants_idempotent_and_scoped(self) -> None:
        source = (r"$\check{\mathrm{o}}_{\mathrm{R}}(A\bigcap B)"
                  r"\bigcap(A\bigcup B)$")
        once = notation_norm.normalize(source)
        self.assertEqual(notation_norm.normalize(once), once)
        scoped = notation_norm.normalize_complement(source)
        self.assertNotIn(r"\check", scoped)
        self.assertEqual(notation_norm.normalize(scoped), once)
        self.assertNotIn(r"\check", once)

    def test_09_normal_check_usage_is_untouched(self) -> None:
        r"""正常重音/向量写法不误伤；拿不准的 o/O/Q 也不动。"""
        sources = (
            r"$\check{x}$",
            r"$\check{\mathrm{v}}$",
            r"$\check{\mathrm{o}}x$",
            r"$\check{\mathrm{o}}$",
            r"$\check{o}$",
            r"$\text{\check{o}}$",
            r"$\check{\partial x}$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_10_fraktur_tilde_variants_become_complement(self) -> None:
        r"""B-004 第 19/17 题：MinerU 把 ∁ 读成花体 \tilde{\mathfrak{Q}}/\mathfrak{O}。

        下角标（含 \mathrm、无花括号）原样搬到 \complement 上；同类的
        \widetilde、\tilde{\complement}、\widetilde{\complement}、\tilde C 一并收。
        """
        pairs = (
            (r"$A \cap (\tilde{\mathfrak{Q}}_U B)$",
             r"$A \cap (\complement_{U} B)$"),
            (r"$A \cap (\tilde{\mathfrak{Q}}_{U} B)$",
             r"$A \cap (\complement_{U} B)$"),
            (r"$\tilde{\mathfrak{Q}}_{U}B=\left\{x\mid x\leq0\text{ 或 }x\geq6\right\}$",
             r"$\complement_{U}B=\left\{x\mid x\leq0\text{ 或 }x\geq6\right\}$"),
            (r"$\tilde{\mathfrak{O}}_{\mathrm{A}}B$",
             r"$\complement_{\mathrm{A}}B$"),
            (r"$\widetilde{\mathfrak{Q}}_{U}B$", r"$\complement_{U}B$"),
            (r"$\check{\mathfrak{Q}}_{U}B$", r"$\complement_{U}B$"),
            (r"$\breve{\mathfrak{O}}_{\mathrm{A}}B$",
             r"$\complement_{\mathrm{A}}B$"),
            (r"$\tilde{\complement}_{U}B$", r"$\complement_{U}B$"),
            (r"$\widetilde{\complement}_{U}B$", r"$\complement_{U}B$"),
            (r"$\tilde\complement_U B$", r"$\complement_{U} B$"),
            (r"$\tilde C_{U}B$", r"$\complement_{U}B$"),
            (r"$\widetilde{C}_{U}B$", r"$\complement_{U}B$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_11_fraktur_tilde_idempotent_and_counter_examples(self) -> None:
        r"""幂等；普通波浪饰 \tilde{x} / \widetilde{AB} 与拿不准的字母不动。"""
        source = (r"$A \cap (\tilde{\mathfrak{Q}}_U B)$，"
                  r"$\tilde{\mathfrak{O}}_{\mathrm{A}}B$，"
                  r"$\tilde{\complement}_{U}B$")
        once = notation_norm.normalize(source)
        self.assertNotIn(r"\tilde", once)
        self.assertEqual(notation_norm.normalize(once), once)
        self.assertEqual(notation_norm.normalize_complement(once), once)
        sources = (
            r"$\tilde{x}$",
            r"$\widetilde{AB}$",
            r"$\tilde{\mathrm{v}}$",
            r"$\tilde{\mathfrak{x}}$",
            r"$\tilde{\mathrm{o}}x$",
            r"$\tilde{C}x$",
            r"$\tilde{C}$",
            r"$\text{\tilde{\mathfrak{Q}}_{U}B}$",
            r"正文 \tilde{\mathfrak{Q}}_{U}B 不碰",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)


class BigSetOperatorTest(unittest.TestCase):
    r"""二元交并的 \bigcap/\bigcup 收敛成 \cap/\cup；带上下限的 N 元写法不动。"""

    def test_01_binary_contexts_become_cap_cup(self) -> None:
        pairs = (
            (r"$A\bigcap B$", r"$A\cap B$"),
            (r"$A \bigcup B$", r"$A \cup B$"),
            (r"$(A\bigcap B)\bigcap(A\bigcup B)$",
             r"$(A\cap B)\cap(A\cup B)$"),
            (r"$(-\infty,0)\bigcup(4,+\infty)$",
             r"$(-\infty,0)\cup(4,+\infty)$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_02_limits_and_unary_usage_are_untouched(self) -> None:
        sources = (
            r"$\bigcap_{i=1}^{n} A_i$",
            r"$\bigcup_{k=1}^{n} B_k$",
            r"$\bigcup\limits_{k=1}^{n} B_k$",
            r"$\bigcap\nolimits_{i=1}^{n} A_i$",
            r"$\bigcap \mathcal{F}$",
            r"$x \in \bigcup \mathcal{F}$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_03_idempotent(self) -> None:
        source = r"$(A\bigcap B)\bigcup C$"
        once = notation_norm.normalize(source)
        self.assertEqual(once, r"$(A\cap B)\cup C$")
        self.assertEqual(notation_norm.normalize(once), once)


class ComplementHostEntryTest(unittest.TestCase):
    """宿主写库、清洗、查重入口都走同一条补集口径。"""

    SOURCE = (r"已知全集 $U$，集合 $M=\left\{x\mid x\leqslant-1\right\}$，"
              r"求 $\left(\check{\partial}_{U} M\right) \cup N$。")

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self._old = os.environ.get("JZO_DATA_DIR")
        os.environ["JZO_DATA_DIR"] = str(self.data)

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def test_01_all_entries_converge(self) -> None:
        expected = (r"已知全集 $U$，集合 $M=\left\{x\mid x\leqslant-1\right\}$，"
                    r"求 $\left(\complement_{U} M\right) \cup N$。")
        self.assertEqual(normalize_latex(self.SOURCE), expected)
        self.assertEqual(clean_dirty_latex(self.SOURCE)["text"], expected)
        self.assertEqual(latex_norm.clean(self.SOURCE)["text"], expected)
        # 查重路会收掉空白、\left\right，只断言补集记号本身。
        compared = latex_compare.normalize_for_compare(self.SOURCE)["text"]
        self.assertIn(r"\complement_{U}M", compared)
        self.assertNotIn(r"\check", compared)
        self.assertNotIn(r"\partial", compared)

    def test_02_rule_is_reported(self) -> None:
        self.assertIn("complement", latex_norm.clean(self.SOURCE)["rules"])
        self.assertIn("complement",
                      latex_compare.normalize_for_compare(self.SOURCE)["rules"])

    def test_03_partial_derivative_survives_every_entry(self) -> None:
        source = r"设 $z=x^{2}y$，求 $\dfrac{\partial z}{\partial x}$ 与 $\partial_{y} z$。"
        for entry in (normalize_latex, clean_dirty_latex, latex_norm.clean):
            out = entry(source)
            text = out["text"] if isinstance(out, dict) else out
            self.assertEqual(text, source, entry)
        # 查重路只改空白与定界，两个 \partial 一个都不许变成 \complement。
        compared = latex_compare.normalize_for_compare(source)["text"]
        self.assertEqual(compared.count(r"\partial"), 3)
        self.assertNotIn(r"\complement", compared)

    def test_04_fraktur_tilde_converges_on_every_entry(self) -> None:
        r"""B-004 第 19 题题干/解析同一条补集口径：写库、清洗、查重全收。"""
        source = (r"已知全集 $U=\mathbb{R}$，"
                  r"若 $a=2$，求 $A \cap (\tilde{\mathfrak{Q}}_{U} B)$；"
                  r"解析 $\tilde{\mathfrak{Q}}_{U}B$、"
                  r"$\tilde{\mathfrak{O}}_{\mathrm{A}}B$。")
        expected = (r"已知全集 $U=\mathbf{R}$，"
                    r"若 $a=2$，求 $A \cap (\complement_{U} B)$；"
                    r"解析 $\complement_{U}B$、"
                    r"$\complement_{\mathrm{A}}B$。")
        self.assertEqual(normalize_latex(source), expected)
        self.assertEqual(clean_dirty_latex(source)["text"], expected)
        self.assertEqual(latex_norm.clean(source)["text"], expected)
        self.assertIn("complement", latex_norm.clean(source)["rules"])
        compared = latex_compare.normalize_for_compare(source)["text"]
        self.assertIn(r"\complement_{U}B", compared)
        self.assertNotIn(r"\tilde", compared)
        # 幂等：再洗一遍逐字不变。
        self.assertEqual(latex_norm.clean(expected)["text"], expected)
        self.assertEqual(normalize_latex(expected), expected)


class ComplementRealPoolTest(unittest.TestCase):
    r"""待审池真题原样搬运（字符串内嵌，不读用户库）：清洗前后对照。"""

    SAMPLES = (
        (
            "p_58fee75992c794111042d34c",
            r"$\left(\check{\partial}_{U} M\right) \cup N$",
            r"$\left(\complement_{U} M\right) \cup N$",
        ),
        (
            "p_7e99b1e9ce49c1d84d188d55",
            r"$A \cap (\breve{\partial}_{U} B)$",
            r"$A \cap (\complement_{U} B)$",
        ),
        (
            "p_6e28299feea61397c1bd7917",
            r"$A \cap (\partial_{\mathbf{R}} B)$",
            r"$A \cap (\complement_{\mathbf{R}} B)$",
        ),
        (
            "p_e3c1206212b79b8197419fea",
            r"$x \in \partial_{R} B$ 是 $x \in \partial_{R} A$ 的充分不必要条件",
            r"$x \in \complement_{R} B$ 是 $x \in \complement_{R} A$ 的充分不必要条件",
        ),
        (
            "p_85537a31fa9e8e7545bb15e0",
            r"$M \cup$ ( $\partial_{U} N$ )",
            r"$M \cup$ ( $\complement_{U} N$ )",
        ),
        (
            "p_03770112088bab1dd16d8fc9",
            r"$\check{\mathrm{o}}_{\mathrm{R}}(A\bigcap B)"
            r"\bigcap(A\bigcup B)$",
            r"$\complement_{\mathrm{R}}(A\cap B)\cap(A\cup B)$",
        ),
        (
            "B-004-q19-stem",
            r"$A \cap (\tilde{\mathfrak{Q}}_U B)$",
            r"$A \cap (\complement_{U} B)$",
        ),
        (
            "B-004-q17-answer",
            r"$\tilde{\mathfrak{O}}_{\mathrm{A}}B = \left\{x\mid 2\leq x\leq 3\right\}$",
            r"$\complement_{\mathrm{A}}B = \left\{x\mid 2\leqslant x\leqslant 3\right\}$",
        ),
    )

    def test_01_real_pool_samples(self) -> None:
        for qid, source, expected in self.SAMPLES:
            with self.subTest(qid=qid):
                self.assertEqual(normalize_latex(source), expected, qid)
                self.assertNotIn(r"\partial", normalize_latex(source), qid)


class SplitSpanTest(unittest.TestCase):
    r"""跨段定界符：被 $ 劈开的 $\left\{ … $ 或 $ … \right\}$ 合并回一段（2026-12-08）。

    真题 p_af59066d5c8406ff54b83fc7 的解析第 ③ 行与「综上所述」行各有一处；
    原样输入、断言修好后的整行原文。
    """

    BROKEN = r"$\left\{x\mid x>1$ 或 $x<-\dfrac{1}{a}\right\}$"
    FIXED = r"$\left\{x\mid x>1\text{或}x<-\dfrac{1}{a}\right\}$"
    BARE_BROKEN = r"${x\mid x>1$ 或 $x<-\dfrac{1}{a}}$"
    BARE_FIXED = r"$\{x\mid x>1\text{或}x<-\dfrac{1}{a}\}$"
    # 宿主入口在结构修好之后还会按记号标准把数学段内的裸 >/< 收成
    # \gt/\lt；notation_norm 只管结构，两者预期分开写。
    HOST_FIXED = r"$\left\{x\mid x\gt1\text{或}x\lt-\dfrac{1}{a}\right\}$"
    HOST_BARE_FIXED = r"$\{x\mid x\gt1\text{或}x\lt-\dfrac{1}{a}\}$"

    # 真题解析原文（原样搬运，字符串内嵌，不读用户库）
    SOLUTION = "\n\n".join((
        r"$$a x ^ {2} + (1 - a) x + a - 2 <   a - 1 \Rightarrow a x ^ {2} + (1 - a) x - 1 <   0$$",
        r"当 $a = 0$ 时，不等式可化为 $x < 1$ ，所以不等式的解集为 $\{x \mid x < 1\}$",
        r"当 a > 0 时， $ax^{2} + (1 - a)x - 1 < 0 \Rightarrow (ax + 1)(x - 1) < 0 "
        r"\Rightarrow -\dfrac{1}{a} < x < 1$ ，",
        r"当 $a < 0$ 时， $ax^2 + (1 - a)x - 1 < 0 \Rightarrow (ax + 1)(x - 1) < 0$",
        r"①当a=-1，解集 $\left\{x\mid x\ne1\right\}$ ，",
        r"②当-1<a<0，解集为 $\left\{x\mid x<1\text{或}x>\dfrac{1}{a}\right\}$ ，",
        r"③当 a<-1，解集为 $\left\{x\mid x>1$ 或 $x<-\dfrac{1}{a}\right\}$ .",
        r"综上所述，",
        r"当 a<-1，不等式的解集为 ${x\mid x>1$ 或 $x<-\dfrac{1}{a}}$ ，",
        r"当 a = -1，不等式的解集为 $\left\{x \mid x \ne 1\right\}$ ，",
        r"当-1<a<0，不等式的解集为 $\left\{x\mid x<1\text{或}x>-\dfrac{1}{a}\right\}$ ，",
        r"当a=0时，不等式的解集为 $\left\{x\mid x<1\right\}$ ，",
        r"当a>0时，不等式的解集为 $\left\{x\left|-\dfrac{1}{a}<x<1\right.\right\}$ .",
    ))

    def test_01_real_solution_two_splits_are_merged(self) -> None:
        out = normalize_latex(self.SOLUTION)
        self.assertIn(r"③当 a<-1，解集为 " + self.HOST_FIXED + r" .", out)
        self.assertIn(r"当 a<-1，不等式的解集为 " + self.HOST_BARE_FIXED + r" ，", out)
        self.assertNotIn(r"$x>1$ 或 $x<-", out)
        self.assertNotIn(r"\text{或}\text{或}", out)
        # 本来就好的两行结构一个字都不许动（符号收口由宿主入口单独负责）。
        for line in (self.SOLUTION.split("\n\n")[5], self.SOLUTION.split("\n\n")[10]):
            self.assertEqual(notation_norm.normalize(line), line)

    def test_02_counter_examples_are_untouched(self) -> None:
        r"""配对的、两段各自配对的、单边定界、\text{} 里有 $ 的，一律不动。"""
        sources = (
            r"$\left\{x\mid x<1\text{或}x>\dfrac{1}{a}\right\}$",
            r"$\{x\mid x\geqslant 5\}$ 或 $\{x\mid x\leqslant -2\}$",
            r"$\left|x\right.$ 与 $\left.y\right|$",
            r"$\left\{x\right.$ 和 $\left.y\right\}$",
            r"$\text{价格 $5$ 元}$",
            r"$\text{a$b}$",
            r"$\{x\mid x\geqslant 5\text{或}x\leqslant -2\}$",
            r"正文 $\left\{x\mid x>1$ 不碰段外",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_03_gap_gate_keeps_unrelated_spans_apart(self) -> None:
        r"""连接词超过 6 字、不是连接词、跨行、跨句的都不合并。"""
        sources = (
            r"$\left\{x\mid x>1$ 或者也就是说 $x<-\dfrac{1}{a}\right\}$",
            r"$\left\{x\mid x>1$ 和集合 $x<-1\right\}$",
            r"$\left\{x\mid x>1$。第二问 $x<-\dfrac{1}{a}\right\}$",
            "$\left\{x\\mid x>1$\n或 $x<-\\dfrac{1}{a}\\right\}$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_04_odd_dollars_line_is_left_alone(self) -> None:
        r"""整行 $ 个数是奇数说明结构坏得更大，不猜。"""
        source = r"$\left\{x\mid x>1$ 或 $x<-\dfrac{1}{a}\right\}$ 与 $"
        self.assertEqual(notation_norm.normalize(source), source)
        self.assertEqual(source.count("$") % 2, 1)

    def test_05_unfixable_stays_and_sanity_reports(self) -> None:
        r"""合完仍不配对：原样保留，体检照报 unbalanced_left_right。"""
        source = r"$\left\{x\mid x>1$ 或 $x<-\dfrac{1}{a}$"
        self.assertEqual(notation_norm.normalize(source), source)
        codes = [issue["code"] for issue in sanity_check(source)]
        self.assertIn("unbalanced_left_right", codes)
        fixed = notation_norm.normalize(self.BROKEN)
        self.assertNotIn("unbalanced_left_right",
                         [issue["code"] for issue in sanity_check(fixed)])

    def test_06_host_entries_converge_and_rule_is_reported(self) -> None:
        self.assertEqual(normalize_latex(self.BROKEN), self.HOST_FIXED)
        self.assertEqual(clean_dirty_latex(self.BROKEN)["text"], self.HOST_FIXED)
        self.assertEqual(latex_norm.clean(self.BROKEN)["text"], self.HOST_FIXED)
        self.assertIn("delimiter_split", latex_norm.clean(self.BROKEN)["rules"])
        self.assertIn("delimiter_split",
                      latex_compare.normalize_for_compare(self.BROKEN)["rules"])
        self.assertEqual(notation_norm.normalize(self.BARE_BROKEN), self.BARE_FIXED)

    def test_07_idempotent(self) -> None:
        once = normalize_latex(self.SOLUTION)
        self.assertEqual(normalize_latex(once), once)
        self.assertEqual(notation_norm.normalize(self.BROKEN), self.FIXED)
        self.assertEqual(notation_norm.normalize(self.FIXED), self.FIXED)
        self.assertEqual(notation_norm.normalize_with_rules(self.FIXED)[1], [])


class SetInclusionTest(unittest.TestCase):
    r"""集合包含关系异体写法收敛到 \subseteq / \subsetneq / \supseteq / \supsetneq。"""

    def test_01_variants_converge(self) -> None:
        pairs = (
            (r"$B \subseteq A$", r"$B \subseteq A$"),
            (r"$B \subseteqq A$", r"$B \subseteq A$"),
            (r"$B \subsetneq A$", r"$B \subsetneq A$"),
            (r"$B \subsetneqq A$", r"$B \subsetneq A$"),
            (r"$B \varsubsetneq A$", r"$B \subsetneq A$"),
            (r"$B \varsubsetneqq A$", r"$B \subsetneq A$"),
            (r"$B \supseteq A$", r"$B \supseteq A$"),
            (r"$B \supseteqq A$", r"$B \supseteq A$"),
            (r"$B \supsetneq A$", r"$B \supsetneq A$"),
            (r"$B \supsetneqq A$", r"$B \supsetneq A$"),
            (r"$B \varsupsetneq A$", r"$B \supsetneq A$"),
            (r"$B \varsupsetneqq A$", r"$B \supsetneq A$"),
            ("$B ⊊ A$", r"$B \subsetneq A$"),
            ("$B ⊋ A$", r"$B \supsetneq A$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)

    def test_02_boundaries_are_untouched(self) -> None:
        sources = (
            r"$B \subset A$",
            r"$B \supset A$",
            r"$B \nsubseteq A$",
            r"$B \not\subseteq A$",
            r"$\text{\subseteq 就是包含于}$",
            r"正文 \subsetneqq 不碰",
            r"$B \varsubsetneqX A$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_03_host_entries_and_idempotent(self) -> None:
        source = r"$A \varsubsetneqq \complement_{\mathbf{R}} B$"
        expected = r"$A \subsetneq \complement_{\mathbf{R}} B$"
        self.assertEqual(normalize_latex(source), expected)
        self.assertEqual(clean_dirty_latex(source)["text"], expected)
        self.assertEqual(latex_norm.clean(source)["text"], expected)
        cleaned = latex_norm.clean(source)
        self.assertIn("set_inclusion", cleaned["rules"])
        self.assertEqual(notation_norm.normalize(expected), expected)
        self.assertEqual(notation_norm.normalize_with_rules(expected)[1], [])


class LogAndBraceBackfillTest(unittest.TestCase):
    r"""回填非标写法：裸对数函数名补反斜杠、dcases 退 cases、漏定界 \right 补 \right.。"""

    def test_01_bare_log_functions_get_backslash(self) -> None:
        pairs = (
            (r"由 $ln 7$ 得", r"由 $\ln 7$ 得"),
            (r"$ln7$", r"$\ln 7$"),
            (r"$y=e^{lnx}$", r"$y=e^{\ln x}$"),
            (r"$log 2 + lg 5$", r"$\log 2 + \lg 5$"),
            (r"$log_2 8$", r"$\log_2 8$"),
            (r"$lg\dfrac{1}{2}$", r"$\lg\dfrac{1}{2}$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)
            self.assertEqual(notation_norm.normalize(expected), expected, source)

    def test_02_log_boundaries_untouched(self) -> None:
        sources = (
            r"$y=\ln 7$",
            r"$y=\log_{2} x$",
            r"$\lg 5$",
            r"$\text{log 与 ln}$",
            r"正文 ln 7 不碰",
            r"$alnx$",
            # 带底数的 OCR 写法留给 answer_quality 的 _repair_logs，不抢答。
            r"$logm2$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_03_dcases_family_falls_back_to_cases(self) -> None:
        pairs = (
            (r"$\begin{dcases}x+1, & x\gt 0 \\ x, & x\leqslant 0\end{dcases}$",
             r"$\begin{cases}x+1, & x\gt 0 \\ x, & x\leqslant 0\end{cases}$"),
            (r"$\begin{dcases*}a\\b\end{dcases*}$",
             r"$\begin{cases}a\\b\end{cases}$"),
            (r"$\begin{rcases}a\\b\end{rcases}$",
             r"$\begin{cases}a\\b\end{cases}$"),
            (r"$\text{\begin{dcases}a\end{dcases}}$",
             r"$\text{\begin{dcases}a\end{dcases}}$"),
        )
        for source, expected in pairs:
            self.assertEqual(notation_norm.normalize(source), expected, source)
            self.assertEqual(notation_norm.normalize(expected), expected, source)

    def test_04_aligned_with_two_ampersands_becomes_cases(self) -> None:
        source = (r"$\operatorname{sgn} x=\left\{\begin{aligned}"
                  r"&1, &x \gt 0 \\ &0, &x = 0 \\ &-1, &x \lt 0\end{aligned}\right$")
        self.assertEqual(
            notation_norm.normalize(source),
            r"$\operatorname{sgn} x=\begin{cases}1, & x \gt 0 \\ "
            r"0, & x = 0 \\ -1, & x \lt 0\end{cases}$")

    def test_05_hanging_right_gets_empty_delimiter(self) -> None:
        # 带尾部逗号的数组拆不进 cases（保守不猜），但漏定界的 \right 必须补成 \right.
        source = (r"$\left\{ \begin{array}{l} a - 2 \lt 3a \\ "
                  r"a - 2 \geqslant -2, \\ 3a \leqslant 3 \end{array} \right$")
        out = notation_norm.normalize(source)
        self.assertIn(r"\right.$", out)
        self.assertNotIn(r"\right$", out)
        self.assertEqual(notation_norm.normalize(out), out)

    def test_06_right_delimiter_boundaries_untouched(self) -> None:
        sources = (
            r"$\left\{x\mid x\gt 0\right.$",
            r"$\left\{x\mid x\gt 0\right\}$",
            r"$A\rightarrow B$",
            r"$\left(x+1\right)$",
            r"$\left|x\right|$",
            r"$\text{\right$}$",
        )
        for source in sources:
            self.assertEqual(notation_norm.normalize(source), source, source)

    def test_07_host_entries_report_rules(self) -> None:
        source = (r"$\begin{dcases}ln 7, & x \gt 0 \\ "
                  r"x, & x \leqslant 0\end{dcases}$")
        expected = (r"$\begin{cases}\ln 7, & x \gt 0 \\ "
                    r"x, & x \leqslant 0\end{cases}$")
        self.assertEqual(normalize_latex(source), expected)
        self.assertEqual(clean_dirty_latex(source)["text"], expected)
        rules = notation_norm.normalize_with_rules(source)[1]
        self.assertIn("cases_env", rules)
        self.assertIn("log_function", rules)
        self.assertEqual(latex_norm.clean(expected)["text"], expected)


if __name__ == "__main__":
    unittest.main()
