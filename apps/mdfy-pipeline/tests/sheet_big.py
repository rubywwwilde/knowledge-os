"""Builders of big invented workbooks and tables for the large-sheet tests (XlsxWriter, constant memory)."""

import xlsxwriter

WORDS = ["North", "South", "East", "West", "Quay", "Pier", "Dock", "Reef"]


def value(row, col):
    """The invented value of a cell, so that expectations can be computed from the formula."""
    if col % 3 == 0:
        return row * (col + 1) + 0.5
    if col % 3 == 1:
        return WORDS[(row + col) % 8]
    return row % 100


def write_sheet(book, name, rows, columns, *, text="", header=True):
    sheet = book.add_worksheet(name)
    for row in range(rows):
        for col in range(columns):
            if row == 0 and header:
                sheet.write_string(0, col, f"Col{col}")
            else:
                item = value(row, col)
                if isinstance(item, str):
                    sheet.write_string(row, col, item + text)
                else:
                    sheet.write_number(row, col, item)
    return sheet


def big_workbook(path, sheets):
    """`sheets` is (name, rows, columns, text) tuples."""
    book = xlsxwriter.Workbook(path, {"constant_memory": True})
    for name, rows, columns, text in sheets:
        write_sheet(book, name, rows, columns, text=text)
    book.close()
