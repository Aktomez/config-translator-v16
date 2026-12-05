"""Модульные и CLI-тесты для транслятора конфигурации (Вариант №16)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from translator import ConfigTranslatorError, translate_to_xml  # noqa: E402


class TestConfigTranslator(unittest.TestCase):
    """Набор тестов лексера, парсера, вычислителя и CLI."""

    def test_numbers_strings_and_names(self) -> None:
        """Проверяет числа, строки q(...) и подстановку констант."""
        src = """
        def base_port := 8080
        port := base_port
        greeting := q(Привет, мир!)
        """
        xml_str = translate_to_xml(src)
        self.assertIn(
            '<entry name="port" type="number">8080</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="greeting" type="string">Привет, мир!</entry>',
            xml_str,
        )

    def test_nested_arrays_and_empty_array(self) -> None:
        """Проверяет пустые и вложенные массивы."""
        src = """
        empty_arr := {}
        matrix := { { 1, 2 }, { 3, q(four) }, { { 5 } } }
        """
        xml_str = translate_to_xml(src)
        self.assertIn(
            '<entry name="empty_arr" type="array" />',
            xml_str,
        )
        self.assertIn('<item type="number">1</item>', xml_str)
        self.assertIn('<item type="string">four</item>', xml_str)
        self.assertIn('<item type="number">5</item>', xml_str)

    def test_arithmetic_postfix_expressions(self) -> None:
        """Проверяет постфиксные арифметические операции."""
        src = """
        def x := 10
        sum_val := $[x 5 +]
        sub_val := $[x 3 -]
        mul_val := $[x 2 *]
        div_val := $[x 4 /]
        complex_val := $[x 2 + 3 * 5 -]
        """
        xml_str = translate_to_xml(src)
        self.assertIn(
            '<entry name="sum_val" type="number">15</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="sub_val" type="number">7</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="mul_val" type="number">20</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="div_val" type="number">2</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="complex_val" type="number">31</entry>',
            xml_str,
        )

    def test_len_and_max_functions(self) -> None:
        """Проверяет функции len и max в разных формах вызова."""
        src = """
        def items := { 12, 45, 7, 99 }
        def nested := { { 4, 18 }, { 25, 3 } }
        count_postfix := $[items len]
        count_call := $[len(items)]
        max_arr_postfix := $[items max]
        max_nested_call := $[max(nested)]
        max_args_call := $[max(10, 50, 25)]
        """
        xml_str = translate_to_xml(src)
        self.assertIn(
            '<entry name="count_postfix" type="number">4</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="count_call" type="number">4</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="max_arr_postfix" type="number">99</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="max_nested_call" type="number">25</entry>',
            xml_str,
        )
        self.assertIn(
            '<entry name="max_args_call" type="number">50</entry>',
            xml_str,
        )

    def test_nested_arrays_with_expressions_and_constants(self) -> None:
        """Проверяет массивы с выражениями и константами внутри."""
        src = """
        def base := 100
        def step := 5
        schedule := {
            $[base step +],
            { $[step 2 *], q(node-a) },
            $[len({ 1, 2, 3 }) base +]
        }
        """
        xml_str = translate_to_xml(src)
        self.assertIn('<item type="number">105</item>', xml_str)
        self.assertIn('<item type="number">10</item>', xml_str)
        self.assertIn('<item type="string">node-a</item>', xml_str)
        self.assertIn('<item type="number">103</item>', xml_str)

    def test_syntax_and_semantic_errors(self) -> None:
        """Проверяет выброс ошибок на некорректных входных данных."""
        invalid_samples = [
            "bad := q(незакрытая строка",
            "bad := { 1, 2, }",
            "bad := $[1 0 /]",
            "bad := $[unknown_const 1 +]",
            "123bad := 10",
            "bad := $[1 2]",
        ]
        for sample in invalid_samples:
            with self.subTest(sample=sample):
                with self.assertRaises(ConfigTranslatorError):
                    translate_to_xml(sample)

    def test_cli_stdin_and_output_file(self) -> None:
        """Проверяет работу CLI через stdin и запись результата в файл."""
        src = "def a := 7\nresult := $[a 6 *]\n"
        script_path = SRC_DIR / "translator.py"
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "out.xml"
            proc = subprocess.run(
                [sys.executable, str(script_path), "-o", str(out_path)],
                input=src,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertTrue(out_path.exists())
            content = out_path.read_text(encoding="utf-8")
            self.assertIn(
                '<entry name="result" type="number">42</entry>',
                content,
            )


if __name__ == "__main__":
    unittest.main()