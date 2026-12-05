"""CLI-транслятор учебного конфигурационного языка (Вариант №16) в XML."""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as et
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Union

Value = Union[int, str, list["Value"]]

BINARY_OPERAND_COUNT = 2
EXPECTED_STACK_SIZE = 1
MIN_MAX_ARGS = 1
SNIPPET_PREVIEW_LEN = 15


class ConfigTranslatorError(Exception):
    """Ошибка лексического/синтаксического анализа или вычисления констант."""


@dataclass(frozen=True)
class Token:
    """Токен входного конфигурационного языка."""

    kind: str
    value: Any
    pos: int
    line: int
    col: int


class Lexer:
    """Лексер учебного конфигурационного языка."""

    TOKEN_SPECS = [
        ("SKIP", r"[ \t\r\n]+"),
        ("COMMENT", r";[^\n]*"),
        ("EXPR_START", r"\$\["),
        ("RBRACKET", r"\]"),
        ("LBRACE", r"\{"),
        ("RBRACE", r"\}"),
        ("COMMA", r","),
        ("ASSIGN", r":="),
        ("PLUS", r"\+"),
        ("MINUS", r"-"),
        ("STAR", r"\*"),
        ("SLASH", r"/"),
        ("LPAREN", r"\("),
        ("RPAREN", r"\)"),
        ("NUMBER", r"\d+"),
        ("NAME", r"[a-z][a-z0-9_]*"),
    ]

    KEYWORDS = {
        "def": "DEF",
        "max": "MAX",
        "len": "LEN",
    }

    def __init__(self, text: str) -> None:
        self.text = text
        self.n = len(text)
        self.pos = 0
        pattern_parts = [
            f"(?P<{name}>{pattern})" for name, pattern in self.TOKEN_SPECS
        ]
        self._master_re = re.compile("|".join(pattern_parts))

    def _line_col(self, idx: int) -> tuple[int, int]:
        """Возвращает номер строки и символа для заданного индекса."""
        line = self.text.count("\n", 0, idx) + 1
        last_nl = self.text.rfind("\n", 0, idx)
        col = idx + 1 if last_nl == -1 else idx - last_nl
        return line, col

    def _read_q_string(self, start_pos: int) -> Token:
        """Читает строку вида q(...) с учётом вложенных скобок."""
        line, col = self._line_col(start_pos)
        idx = start_pos + BINARY_OPERAND_COUNT
        depth = EXPECTED_STACK_SIZE
        chars: list[str] = []

        while idx < self.n and depth > 0:
            ch = self.text[idx]
            if ch == "(":
                depth += 1
                chars.append(ch)
            elif ch == ")":
                depth -= 1
                if depth > 0:
                    chars.append(ch)
            else:
                chars.append(ch)
            idx += 1

        if depth != 0:
            raise ConfigTranslatorError(
                f"Незакрытая строка q(...) на строке {line}, символ {col}"
            )

        return Token("STRING", "".join(chars), start_pos, line, col)

    def _build_token(self, kind: str, raw: str, start: int) -> Token:
        """Создаёт объект Token по совпадению регулярного выражения."""
        line, col = self._line_col(start)
        if kind == "NUMBER":
            return Token("NUMBER", int(raw), start, line, col)
        if kind == "NAME":
            mapped_kind = self.KEYWORDS.get(raw, "NAME")
            return Token(mapped_kind, raw, start, line, col)
        return Token(kind, raw, start, line, col)

    def tokenize(self) -> list[Token]:
        """Разбивает исходный текст на последовательность токенов."""
        tokens: list[Token] = []
        while self.pos < self.n:
            if self.text.startswith("q(", self.pos):
                tok = self._read_q_string(self.pos)
                tokens.append(tok)
                self.pos = tok.pos + BINARY_OPERAND_COUNT + len(tok.value) + 1
                continue

            match = self._master_re.match(self.text, self.pos)
            if not match:
                line, col = self._line_col(self.pos)
                end_idx = self.pos + SNIPPET_PREVIEW_LEN
                snippet = repr(self.text[self.pos : end_idx])
                raise ConfigTranslatorError(
                    f"Неожиданный символ {snippet} на строке {line}, "
                    f"символ {col}"
                )

            kind = match.lastgroup
            assert kind is not None
            raw = match.group()
            start = match.start()
            self.pos = match.end()

            if kind not in ("SKIP", "COMMENT"):
                tokens.append(self._build_token(kind, raw, start))

        eof_pos = self._line_col(self.n)
        tokens.append(Token("EOF", None, self.n, eof_pos[0], eof_pos[1]))
        return tokens


class Parser:
    """Парсер и вычислитель констант на этапе трансляции."""

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.idx = 0
        self.constants: dict[str, Value] = {}

    @property
    def current(self) -> Token:
        """Возвращает текущий токен."""
        return self.tokens[self.idx]

    def eat(self, expected_kind: str) -> Token:
        """Проверяет тип текущего токена и сдвигает позицию."""
        tok = self.current
        if tok.kind != expected_kind:
            raise ConfigTranslatorError(
                f"Ожидался токен {expected_kind}, но встречен "
                f"{tok.kind} ({tok.value!r}) на строке {tok.line}, "
                f"символ {tok.col}"
            )
        self.idx += 1
        return tok

    def parse_program(self) -> list[tuple[str, Value]]:
        """Разбирает программу и возвращает список записей верхнего уровня."""
        entries: list[tuple[str, Value]] = []
        while self.current.kind != "EOF":
            if self.current.kind == "DEF":
                self._parse_const_def()
            elif self.current.kind == "NAME":
                name_tok = self.eat("NAME")
                self.eat("ASSIGN")
                entries.append((name_tok.value, self.parse_value()))
            else:
                tok = self.current
                raise ConfigTranslatorError(
                    f"Ожидалось объявление ('def имя := ...' или "
                    f"'имя := ...'), но встречен {tok.kind} ({tok.value!r}) "
                    f"на строке {tok.line}, символ {tok.col}"
                )
        return entries

    def _parse_const_def(self) -> None:
        """Разбирает объявление константы def имя := значение."""
        def_tok = self.eat("DEF")
        name_tok = self.eat("NAME")
        self.eat("ASSIGN")
        val = self.parse_value()
        if name_tok.value in self.constants:
            raise ConfigTranslatorError(
                f"Повторное объявление константы '{name_tok.value}' "
                f"на строке {def_tok.line}, символ {def_tok.col}"
            )
        self.constants[name_tok.value] = val

    def parse_value(self) -> Value:
        """Разбирает значение (число, строку, массив, выражение или имя)."""
        tok = self.current
        if tok.kind == "NUMBER":
            self.eat("NUMBER")
            return int(tok.value)
        if tok.kind == "STRING":
            self.eat("STRING")
            return str(tok.value)
        if tok.kind == "LBRACE":
            return self.parse_array()
        if tok.kind == "EXPR_START":
            return self.parse_postfix_expr()
        if tok.kind == "NAME":
            return self._resolve_name(tok)

        raise ConfigTranslatorError(
            f"Ожидалось значение, но встречен {tok.kind} ({tok.value!r}) "
            f"на строке {tok.line}, символ {tok.col}"
        )

    def _resolve_name(self, tok: Token) -> Value:
        """Возвращает значение константы по имени токена."""
        self.eat("NAME")
        if tok.value not in self.constants:
            raise ConfigTranslatorError(
                f"Неизвестное имя '{tok.value}' на строке {tok.line}, "
                f"символ {tok.col}"
            )
        return self.constants[tok.value]

    def parse_array(self) -> list[Value]:
        """Разбирает массив вида { elem1, elem2 }."""
        self.eat("LBRACE")
        items: list[Value] = []
        if self.current.kind == "RBRACE":
            self.eat("RBRACE")
            return items

        items.append(self.parse_value())
        while self.current.kind == "COMMA":
            self.eat("COMMA")
            if self.current.kind == "RBRACE":
                raise ConfigTranslatorError(
                    f"Лишняя запятая перед '}}' на строке {self.current.line}, "
                    f"символ {self.current.col}"
                )
            items.append(self.parse_value())

        self.eat("RBRACE")
        return items

    def _flatten_numbers(self, val: Value, line: int, col: int) -> list[int]:
        """Раскрывает вложенные списки чисел для вычисления max()."""
        if isinstance(val, int):
            return [val]
        if isinstance(val, list):
            result: list[int] = []
            for item in val:
                result.extend(self._flatten_numbers(item, line, col))
            return result
        raise ConfigTranslatorError(
            f"Ожидалось число или массив чисел для max(), получено "
            f"{type(val).__name__} на строке {line}, символ {col}"
        )

    def _apply_binary_op(self, tok: Token, stack: list[Value]) -> None:
        """Применяет бинарную арифметическую операцию к двум элементам стека."""
        self.eat(tok.kind)
        if len(stack) < BINARY_OPERAND_COUNT:
            raise ConfigTranslatorError(
                f"Недостаточно операндов для операции '{tok.value}' "
                f"на строке {tok.line}, символ {tok.col}"
            )
        rhs = stack.pop()
        lhs = stack.pop()
        if not isinstance(lhs, int) or not isinstance(rhs, int):
            raise ConfigTranslatorError(
                f"Операция '{tok.value}' применима только к числам "
                f"на строке {tok.line}, символ {tok.col}"
            )
        stack.append(self._calc_binary(tok, lhs, rhs))

    @staticmethod
    def _calc_binary(tok: Token, lhs: int, rhs: int) -> int:
        """Вычисляет результат арифметической операции над двумя числами."""
        if tok.kind == "PLUS":
            return lhs + rhs
        if tok.kind == "MINUS":
            return lhs - rhs
        if tok.kind == "STAR":
            return lhs * rhs
        if rhs == 0:
            raise ConfigTranslatorError(
                f"Деление на ноль в выражении на строке {tok.line}, "
                f"символ {tok.col}"
            )
        return lhs // rhs

    def _apply_len(self, tok: Token, stack: list[Value]) -> None:
        """Вычисляет длину массива или строки в постфиксном выражении."""
        self.eat("LEN")
        if self.current.kind == "LPAREN":
            self.eat("LPAREN")
            arg = self.parse_value()
            self.eat("RPAREN")
            if not isinstance(arg, (list, str)):
                raise ConfigTranslatorError(
                    f"len() ожидает массив или строку на строке {tok.line}, "
                    f"символ {tok.col}"
                )
            stack.append(len(arg))
            return

        if not stack:
            raise ConfigTranslatorError(
                f"Недостаточно операндов для len на строке {tok.line}, "
                f"символ {tok.col}"
            )
        arg = stack.pop()
        if not isinstance(arg, (list, str)):
            raise ConfigTranslatorError(
                f"len применим только к массиву или строке на строке {tok.line}, "
                f"символ {tok.col}"
            )
        stack.append(len(arg))

    def _eval_max_call(self, tok: Token) -> int:
        """Вычисляет max(...) при вызове в скобочной форме."""
        self.eat("LPAREN")
        args: list[Value] = []
        if self.current.kind != "RPAREN":
            args.append(self.parse_value())
            while self.current.kind == "COMMA":
                self.eat("COMMA")
                args.append(self.parse_value())
        self.eat("RPAREN")

        nums: list[int] = []
        for item in args:
            nums.extend(self._flatten_numbers(item, tok.line, tok.col))
        if len(nums) < MIN_MAX_ARGS:
            raise ConfigTranslatorError(
                f"max() требует хотя бы один числовой аргумент "
                f"на строке {tok.line}, символ {tok.col}"
            )
        return max(nums)

    def _apply_max(self, tok: Token, stack: list[Value]) -> None:
        """Вычисляет максимум в постфиксном выражении."""
        self.eat("MAX")
        if self.current.kind == "LPAREN":
            stack.append(self._eval_max_call(tok))
            return

        if not stack:
            raise ConfigTranslatorError(
                f"Недостаточно операндов для max на строке {tok.line}, "
                f"символ {tok.col}"
            )
        top = stack.pop()
        if isinstance(top, list):
            nums = self._flatten_numbers(top, tok.line, tok.col)
            if len(nums) < MIN_MAX_ARGS:
                raise ConfigTranslatorError(
                    f"max не определён для пустого массива на строке "
                    f"{tok.line}, символ {tok.col}"
                )
            stack.append(max(nums))
        elif isinstance(top, int):
            if stack and isinstance(stack[-1], int):
                prev = stack.pop()
                assert isinstance(prev, int)
                stack.append(max(prev, top))
            else:
                stack.append(top)
        else:
            raise ConfigTranslatorError(
                f"max неприменим к типу {type(top).__name__} на строке "
                f"{tok.line}, символ {tok.col}"
            )

    def _step_postfix_token(self, tok: Token, stack: list[Value]) -> None:
        """Обрабатывает один токен внутри постфиксного выражения $[...]."""
        if tok.kind == "NUMBER":
            self.eat("NUMBER")
            stack.append(int(tok.value))
        elif tok.kind == "STRING":
            self.eat("STRING")
            stack.append(str(tok.value))
        elif tok.kind == "LBRACE":
            stack.append(self.parse_array())
        elif tok.kind == "NAME":
            stack.append(self._resolve_name(tok))
        elif tok.kind in ("PLUS", "MINUS", "STAR", "SLASH"):
            self._apply_binary_op(tok, stack)
        elif tok.kind == "LEN":
            self._apply_len(tok, stack)
        elif tok.kind == "MAX":
            self._apply_max(tok, stack)
        else:
            raise ConfigTranslatorError(
                f"Недопустимый токен {tok.kind} ({tok.value!r}) "
                f"в константном выражении на строке {tok.line}, "
                f"символ {tok.col}"
            )

    def parse_postfix_expr(self) -> Value:
        """Вычисляет постфиксное выражение $[ ... ] на этапе трансляции."""
        start_tok = self.eat("EXPR_START")
        stack: list[Value] = []

        while self.current.kind != "RBRACKET":
            if self.current.kind == "EOF":
                raise ConfigTranslatorError(
                    f"Незакрытое константное выражение $[...] начиная со "
                    f"строки {start_tok.line}, символ {start_tok.col}"
                )
            self._step_postfix_token(self.current, stack)

        self.eat("RBRACKET")

        if len(stack) != EXPECTED_STACK_SIZE:
            raise ConfigTranslatorError(
                f"Константное выражение должно оставлять ровно одно значение "
                f"на стеке (осталось {len(stack)}) начиная со строки "
                f"{start_tok.line}, символ {start_tok.col}"
            )

        return stack[0]


def _value_to_xml(
    val: Value,
    tag_name: str = "value",
    attrs: dict[str, str] | None = None,
) -> et.Element:
    """Преобразует значение конфигурационного языка в XML-элемент."""
    elem_attrs = dict(attrs) if attrs else {}
    if isinstance(val, bool):
        elem = et.Element(tag_name, elem_attrs)
        elem.text = str(val).lower()
        return elem
    if isinstance(val, int):
        elem_attrs["type"] = "number"
        elem = et.Element(tag_name, elem_attrs)
        elem.text = str(val)
        return elem
    if isinstance(val, str):
        elem_attrs["type"] = "string"
        elem = et.Element(tag_name, elem_attrs)
        elem.text = val
        return elem
    if isinstance(val, list):
        elem_attrs["type"] = "array"
        elem = et.Element(tag_name, elem_attrs)
        for item in val:
            elem.append(_value_to_xml(item, tag_name="item"))
        return elem

    raise ConfigTranslatorError(
        f"Неподдерживаемый тип значения: {type(val).__name__}"
    )


def translate_to_xml(source_text: str) -> str:
    """Транслирует исходный текст конфигурационного языка в строку XML."""
    lexer = Lexer(source_text)
    tokens = lexer.tokenize()
    parser = Parser(tokens)
    entries = parser.parse_program()

    root = et.Element("config")
    for name, val in entries:
        root.append(_value_to_xml(val, tag_name="entry", attrs={"name": name}))

    et.indent(root, space="  ")
    xml_body = et.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="utf-8"?>\n{xml_body}\n'


def build_arg_parser() -> argparse.ArgumentParser:
    """Создаёт парсер аргументов командной строки."""
    parser = argparse.ArgumentParser(
        description=(
            "Транслятор учебного конфигурационного языка (Вариант №16) в XML."
        )
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        type=Path,
        help="Путь к выходному XML-файлу",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Точка входа CLI-утилиты."""
    arg_parser = build_arg_parser()
    args = arg_parser.parse_args(argv)

    try:
        source_text = sys.stdin.read()
        xml_output = translate_to_xml(source_text)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(xml_output, encoding="utf-8")
    except ConfigTranslatorError as exc:
        print(f"Ошибка трансляции: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Ошибка ввода-вывода файла: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())