#!/usr/bin/env python3
"""CLI-транслятор учебного конфигурационного языка (Вариант №16) в XML."""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Union

Value = Union[int, str, list["Value"]]


class ConfigTranslatorError(Exception):
    """Ошибка лексического/синтаксического анализа или вычисления констант."""


@dataclass(frozen=True)
class Token:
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

    def __init__(self, text: str) -> None:
        self.text = text
        self.n = len(text)
        self.pos = 0
        self._master_re = re.compile(
            "|".join(f"(?P<{name}>{pattern})" for name, pattern in self.TOKEN_SPECS)
        )

    def _line_col(self, idx: int) -> tuple[int, int]:
        line = self.text.count("\n", 0, idx) + 1
        last_nl = self.text.rfind("\n", 0, idx)
        col = idx + 1 if last_nl == -1 else idx - last_nl
        return line, col

    def _read_q_string(self, start_pos: int) -> Token:
        """Читает строку вида q(Это строка) с учётом вложенных круглых скобок."""
        line, col = self._line_col(start_pos)
        i = start_pos + 2
        depth = 1
        chars: list[str] = []

        while i < self.n and depth > 0:
            ch = self.text[i]
            if ch == "(":
                depth += 1
                chars.append(ch)
            elif ch == ")":
                depth -= 1
                if depth > 0:
                    chars.append(ch)
            else:
                chars.append(ch)
            i += 1

        if depth != 0:
            raise ConfigTranslatorError(
                f"Незакрытая строка q(...) на строке {line}, символ {col}"
            )

        return Token("STRING", "".join(chars), start_pos, line, col)

    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        while self.pos < self.n:
            if self.text.startswith("q(", self.pos):
                tok = self._read_q_string(self.pos)
                tokens.append(tok)
                self.pos = tok.pos + 2 + len(tok.value) + 1
                continue

            match = self._master_re.match(self.text, self.pos)
            if not match:
                line, col = self._line_col(self.pos)
                snippet = repr(self.text[self.pos : self.pos + 15])
                raise ConfigTranslatorError(
                    f"Неожиданный символ {snippet} на строке {line}, символ {col}"
                )

            kind = match.lastgroup
            assert kind is not None
            raw = match.group()
            line, col = self._line_col(self.pos)
            self.pos = match.end()

            if kind in ("SKIP", "COMMENT"):
                continue
            if kind == "NUMBER":
                tokens.append(Token("NUMBER", int(raw), match.start(), line, col))
            elif kind == "NAME":
                if raw == "def":
                    tokens.append(Token("DEF", raw, match.start(), line, col))
                elif raw == "max":
                    tokens.append(Token("MAX", raw, match.start(), line, col))
                elif raw == "len":
                    tokens.append(Token("LEN", raw, match.start(), line, col))
                else:
                    tokens.append(Token("NAME", raw, match.start(), line, col))
            else:
                tokens.append(Token(kind, raw, match.start(), line, col))

        tokens.append(Token("EOF", None, self.n, *self._line_col(self.n)))
        return tokens


class Parser:
    """Парсер и вычислитель констант на этапе трансляции."""

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.idx = 0
        self.constants: dict[str, Value] = {}

    @property
    def current(self) -> Token:
        return self.tokens[self.idx]

    def eat(self, expected_kind: str) -> Token:
        tok = self.current
        if tok.kind != expected_kind:
            raise ConfigTranslatorError(
                f"Ожидался токен {expected_kind}, но встречен {tok.kind} ({tok.value!r}) "
                f"на строке {tok.line}, символ {tok.col}"
            )
        self.idx += 1
        return tok

    def parse_program(self) -> list[tuple[str, Value]]:
        entries: list[tuple[str, Value]] = []
        while self.current.kind != "EOF":
            if self.current.kind == "DEF":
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
            elif self.current.kind == "NAME":
                name_tok = self.eat("NAME")
                self.eat("ASSIGN")
                val = self.parse_value()
                entries.append((name_tok.value, val))
            else:
                tok = self.current
                raise ConfigTranslatorError(
                    f"Ожидалось объявление ('def имя := ...' или 'имя := ...'), "
                    f"но встречен {tok.kind} ({tok.value!r}) на строке {tok.line}, символ {tok.col}"
                )
        return entries

    def parse_value(self) -> Value:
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
            self.eat("NAME")
            if tok.value not in self.constants:
                raise ConfigTranslatorError(
                    f"Неизвестное имя '{tok.value}' на строке {tok.line}, символ {tok.col}"
                )
            return self.constants[tok.value]

        raise ConfigTranslatorError(
            f"Ожидалось значение, но встречен {tok.kind} ({tok.value!r}) "
            f"на строке {tok.line}, символ {tok.col}"
        )

    def parse_array(self) -> list[Value]:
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
        if isinstance(val, int):
            return [val]
        if isinstance(val, list):
            result: list[int] = []
            for item in val:
                result.extend(self._flatten_numbers(item, line, col))
            return result
        raise ConfigTranslatorError(
            f"Ожидалось число или массив чисел для max(), получено {type(val).__name__} "
            f"на строке {line}, символ {col}"
        )

    def parse_postfix_expr(self) -> Value:
        """Вычисляет постфиксное выражение $[ ... ] на этапе трансляции."""
        start_tok = self.eat("EXPR_START")
        stack: list[Value] = []

        while self.current.kind != "RBRACKET":
            tok = self.current
            if tok.kind == "EOF":
                raise ConfigTranslatorError(
                    f"Незакрытое константное выражение $[...] начиная со строки {start_tok.line}, "
                    f"символ {start_tok.col}"
                )

            if tok.kind == "NUMBER":
                self.eat("NUMBER")
                stack.append(int(tok.value))

            elif tok.kind == "STRING":
                self.eat("STRING")
                stack.append(str(tok.value))

            elif tok.kind == "LBRACE":
                stack.append(self.parse_array())

            elif tok.kind == "NAME":
                self.eat("NAME")
                if tok.value not in self.constants:
                    raise ConfigTranslatorError(
                        f"Неизвестная константа '{tok.value}' в выражении на строке {tok.line}, "
                        f"символ {tok.col}"
                    )
                stack.append(self.constants[tok.value])

            elif tok.kind in ("PLUS", "MINUS", "STAR", "SLASH"):
                self.eat(tok.kind)
                if len(stack) < 2:
                    raise ConfigTranslatorError(
                        f"Недостаточно операндов для операции '{tok.value}' на строке {tok.line}, "
                        f"символ {tok.col}"
                    )
                b = stack.pop()
                a = stack.pop()
                if not isinstance(a, int) or not isinstance(b, int):
                    raise ConfigTranslatorError(
                        f"Операция '{tok.value}' применима только к числам на строке {tok.line}, "
                        f"символ {tok.col}"
                    )
                if tok.kind == "PLUS":
                    stack.append(a + b)
                elif tok.kind == "MINUS":
                    stack.append(a - b)
                elif tok.kind == "STAR":
                    stack.append(a * b)
                elif tok.kind == "SLASH":
                    if b == 0:
                        raise ConfigTranslatorError(
                            f"Деление на ноль в выражении на строке {tok.line}, "
                            f"символ {tok.col}"
                        )
                    stack.append(a // b)

            elif tok.kind == "LEN":
                self.eat("LEN")
                if self.current.kind == "LPAREN":
                    self.eat("LPAREN")
                    arg = self.parse_value()
                    self.eat("RPAREN")
                    if isinstance(arg, (list, str)):
                        stack.append(len(arg))
                    else:
                        raise ConfigTranslatorError(
                            f"len() ожидает массив или строку на строке {tok.line}, "
                            f"символ {tok.col}"
                        )
                else:
                    if not stack:
                        raise ConfigTranslatorError(
                            f"Недостаточно операндов для len на строке {tok.line}, "
                            f"символ {tok.col}"
                        )
                    arg = stack.pop()
                    if isinstance(arg, (list, str)):
                        stack.append(len(arg))
                    else:
                        raise ConfigTranslatorError(
                            f"len применим только к массиву или строке на строке {tok.line}, "
                            f"символ {tok.col}"
                        )

            elif tok.kind == "MAX":
                self.eat("MAX")
                if self.current.kind == "LPAREN":
                    self.eat("LPAREN")
                    args: list[Value] = []
                    if self.current.kind != "RPAREN":
                        args.append(self.parse_value())
                        while self.current.kind == "COMMA":
                            self.eat("COMMA")
                            args.append(self.parse_value())
                    self.eat("RPAREN")
                    nums: list[int] = []
                    for a_val in args:
                        nums.extend(self._flatten_numbers(a_val, tok.line, tok.col))
                    if not nums:
                        raise ConfigTranslatorError(
                            f"max() требует хотя бы один числовой аргумент на строке {tok.line}, "
                            f"символ {tok.col}"
                        )
                    stack.append(max(nums))
                else:
                    if not stack:
                        raise ConfigTranslatorError(
                            f"Недостаточно операндов для max на строке {tok.line}, "
                            f"символ {tok.col}"
                        )
                    top = stack.pop()
                    if isinstance(top, list):
                        nums = self._flatten_numbers(top, tok.line, tok.col)
                        if not nums:
                            raise ConfigTranslatorError(
                                f"max не определён для пустого массива на строке {tok.line}, "
                                f"символ {tok.col}"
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
                            f"max неприменим к типу {type(top).__name__} на строке {tok.line}, "
                            f"символ {tok.col}"
                        )

            else:
                raise ConfigTranslatorError(
                    f"Недопустимый токен {tok.kind} ({tok.value!r}) в константном выражении "
                    f"на строке {tok.line}, символ {tok.col}"
                )

        self.eat("RBRACKET")

        if len(stack) != 1:
            raise ConfigTranslatorError(
                f"Константное выражение должно оставлять ровно одно значение на стеке "
                f"(осталось {len(stack)}) начиная со строки {start_tok.line}, символ {start_tok.col}"
            )

        return stack[0]


def _value_to_xml(val: Value, tag_name: str = "value", attrs: dict[str, str] | None = None) -> ET.Element:
    elem_attrs = dict(attrs) if attrs else {}
    if isinstance(val, bool):
        elem = ET.Element(tag_name, elem_attrs)
        elem.text = str(val).lower()
        return elem
    if isinstance(val, int):
        elem_attrs["type"] = "number"
        elem = ET.Element(tag_name, elem_attrs)
        elem.text = str(val)
        return elem
    if isinstance(val, str):
        elem_attrs["type"] = "string"
        elem = ET.Element(tag_name, elem_attrs)
        elem.text = val
        return elem
    if isinstance(val, list):
        elem_attrs["type"] = "array"
        elem = ET.Element(tag_name, elem_attrs)
        for item in val:
            elem.append(_value_to_xml(item, tag_name="item"))
        return elem

    raise ConfigTranslatorError(f"Неподдерживаемый тип значения: {type(val).__name__}")


def translate_to_xml(source_text: str) -> str:
    """Транслирует исходный текст конфигурационного языка в строку XML."""
    lexer = Lexer(source_text)
    tokens = lexer.tokenize()
    parser = Parser(tokens)
    entries = parser.parse_program()

    root = ET.Element("config")
    for name, val in entries:
        root.append(_value_to_xml(val, tag_name="entry", attrs={"name": name}))

    ET.indent(root, space="  ")
    xml_body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="utf-8"?>\n{xml_body}\n'


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Транслятор учебного конфигурационного языка (Вариант №16) в XML."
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