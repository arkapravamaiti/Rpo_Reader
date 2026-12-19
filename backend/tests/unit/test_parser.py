"""Phase 3 unit and integration tests for Python AST parsing and extraction."""

from __future__ import annotations

from pathlib import Path

from repomind.config import get_settings
from repomind.contracts import ParseStatus, SymbolType
from repomind.ingestion.scanner import RepositoryScanner
from repomind.parser.python_parser import PythonParser, derive_module_name


def test_derive_module_name() -> None:
    assert derive_module_name("app.py") == "app"
    assert derive_module_name("billing/calculator.py") == "billing.calculator"
    assert derive_module_name("billing/__init__.py") == "billing"


def test_extracts_classes_methods_functions_nested_and_async() -> None:
    source = """\
@service_tag("billing")
class InvoiceService(BaseService):
    @staticmethod
    def create_invoice(price: float, tax: float = 0.18) -> float:
        def inner_discount(amount: float) -> float:
            return amount * 0.9

        return calculate_total(inner_discount(price), tax)

    async def send_receipt(self, email: str) -> bool:
        return await self.mailer.deliver(email)


def calculate_total(price: float, tax: float = 0.18) -> float:
    return price * (1 + tax)


async def sync_invoices() -> None:
    pass
"""
    parser = PythonParser()
    result = parser.parse_source(source, file_path="billing/invoice.py", repository_id="repo-1")

    assert result.parse_status == ParseStatus.PARSED
    assert result.parse_error is None
    assert result.module_name == "billing.invoice"

    by_qname = {sym.qualified_name: sym for sym in result.symbols}
    assert list(by_qname.keys()) == [
        "billing.invoice.InvoiceService",
        "billing.invoice.InvoiceService.create_invoice",
        "billing.invoice.InvoiceService.create_invoice.inner_discount",
        "billing.invoice.InvoiceService.send_receipt",
        "billing.invoice.calculate_total",
        "billing.invoice.sync_invoices",
    ]

    cls_sym = by_qname["billing.invoice.InvoiceService"]
    assert cls_sym.symbol_type == SymbolType.CLASS
    assert cls_sym.bases == ["BaseService"]
    assert cls_sym.decorators == ["service_tag('billing')"]
    assert cls_sym.start_line == 2
    assert cls_sym.end_line == 11

    method_sym = by_qname["billing.invoice.InvoiceService.create_invoice"]
    assert method_sym.symbol_type == SymbolType.METHOD
    assert method_sym.parent_class == "InvoiceService"
    assert method_sym.parent_qualified_name == "billing.invoice.InvoiceService"
    assert method_sym.decorators == ["staticmethod"]
    assert method_sym.is_async is False
    assert method_sym.signature == "def create_invoice(price: float, tax: float = 0.18) -> float"
    assert method_sym.start_line == 4
    assert method_sym.end_line == 8

    nested_sym = by_qname["billing.invoice.InvoiceService.create_invoice.inner_discount"]
    assert nested_sym.symbol_type == SymbolType.FUNCTION
    assert nested_sym.parent_class is None
    assert nested_sym.parent_qualified_name == "billing.invoice.InvoiceService.create_invoice"
    assert nested_sym.start_line == 5
    assert nested_sym.end_line == 6

    async_method = by_qname["billing.invoice.InvoiceService.send_receipt"]
    assert async_method.symbol_type == SymbolType.ASYNC_METHOD
    assert async_method.parent_class == "InvoiceService"
    assert async_method.is_async is True

    async_fn = by_qname["billing.invoice.sync_invoices"]
    assert async_fn.symbol_type == SymbolType.ASYNC_FUNCTION
    assert async_fn.is_async is True


def test_symbol_id_stable_across_line_shifts_and_unique_for_duplicates() -> None:
    src_v1 = """\
if FEATURE_FLAG:
    def compute(x):
        return x + 1
else:
    def compute(x):
        return x + 2
"""
    src_v2 = "\n\n\n" + src_v1  # Shifts every line down by 3

    parser = PythonParser()
    res1 = parser.parse_source(src_v1, file_path="mod.py", repository_id="repo-1")
    res2 = parser.parse_source(src_v2, file_path="mod.py", repository_id="repo-1")

    assert len(res1.symbols) == 2
    assert res1.symbols[0].id != res1.symbols[1].id
    assert [s.id for s in res1.symbols] == [s.id for s in res2.symbols]
    assert res2.symbols[0].start_line == res1.symbols[0].start_line + 3


def test_extracts_imports_and_calls_including_dynamic_and_decorator_scopes() -> None:
    source = """\
import os, json as json_lib
from .calculator import calculate_total as calc
from ..shared import *

def make_marker():
    return lambda fn: fn

@make_marker()
def process(service, key):
    from typing import Any
    a = calc(10)
    b = service.client.send()
    c = getattr(service, key)()
    d = handlers[key](a, b)
    return (a, b, c, d)
"""
    parser = PythonParser()
    result = parser.parse_source(source, file_path="billing/runner.py")

    assert result.parse_status == ParseStatus.PARSED
    assert [(i.name, i.module, i.alias, i.level, i.is_from, i.is_star, i.scope_qualified_name) for i in result.imports] == [
        ("os", None, None, 0, False, False, "billing.runner"),
        ("json", None, "json_lib", 0, False, False, "billing.runner"),
        ("calculate_total", "calculator", "calc", 1, True, False, "billing.runner"),
        ("*", "shared", None, 2, True, True, "billing.runner"),
        ("Any", "typing", None, 0, True, False, "billing.runner.process"),
    ]

    calls = [
        (c.caller_qualified_name, c.callee_expression, c.receiver, c.callee_name, c.is_dynamic, c.line)
        for c in result.calls
    ]
    assert calls == [
        ("billing.runner", "make_marker", None, "make_marker", False, 8),
        ("billing.runner.process", "calc", None, "calc", False, 11),
        ("billing.runner.process", "service.client.send", "service.client", "send", False, 12),
        ("billing.runner.process", "getattr(service, key)", None, None, True, 13),
        ("billing.runner.process", "getattr", None, "getattr", False, 13),
        ("billing.runner.process", "handlers[key]", None, None, True, 14),
    ]


def test_invalid_python_files_record_errors_without_crashing_repository_parse(tmp_path: Path) -> None:
    repo = tmp_path / "mixed_repo"
    repo.mkdir()
    (repo / "valid.py").write_text("def ok():\n    return 42\n", encoding="utf-8")
    (repo / "broken_syntax.py").write_text("def oops(:\n    pass\n", encoding="utf-8")
    (repo / "bad_encoding.py").write_bytes(b"def f():\n    return '\xff\xfe'\n")
    (repo / "notes.md").write_text("# ignored by python parser\n", encoding="utf-8")

    settings = get_settings(data_dir=tmp_path / "data")
    inventory = RepositoryScanner(settings).scan("mixed-repo", repo)
    results = PythonParser().parse_repository_files(
        repo,
        inventory.eligible_files,
        repository_id="mixed-repo",
    )

    by_path = {res.file_path: res for res in results}
    assert set(by_path.keys()) == {"bad_encoding.py", "broken_syntax.py", "valid.py"}

    assert by_path["valid.py"].parse_status == ParseStatus.PARSED
    assert [s.name for s in by_path["valid.py"].symbols] == ["ok"]

    assert by_path["broken_syntax.py"].parse_status == ParseStatus.FAILED
    assert by_path["broken_syntax.py"].parse_error is not None
    assert by_path["broken_syntax.py"].parse_error.error_type == "SyntaxError"
    assert by_path["broken_syntax.py"].parse_error.line == 1

    assert by_path["bad_encoding.py"].parse_status == ParseStatus.FAILED
    assert by_path["bad_encoding.py"].parse_error is not None
    assert by_path["bad_encoding.py"].parse_error.error_type == "UnicodeDecodeError"
