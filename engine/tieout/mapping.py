"""Chart of accounts: the DIB source chart (German SKR03-style numbers) mapped
to a COUNT-style US chart. Two many-to-one merges, as real conversions do:
both bank accounts collapse into one operating account, and wages + salaries
collapse into one payroll account.
"""
from __future__ import annotations

# accountNumber -> (name, COUNT account type)
TARGET_CHART: dict[str, tuple[str, str]] = {
    "1000": ("Cash on hand", "Assets"),
    "1010": ("Operating bank account", "Assets"),
    "1200": ("Accounts receivable", "Assets"),
    "1350": ("Input tax receivable", "Assets"),
    "1400": ("Prepaid expenses", "Assets"),
    "2000": ("Accounts payable", "Liabilities"),
    "2200": ("Sales tax payable", "Liabilities"),
    "2400": ("Accrued liabilities", "Liabilities"),
    "3000": ("Opening balance equity", "Equity"),
    "3200": ("Retained earnings", "Equity"),
    "4000": ("Sales", "Income"),
    "4900": ("Other income", "Income"),
    "5000": ("Cost of goods sold", "Expenses"),
    "6000": ("Payroll", "Expenses"),
    "6010": ("Payroll taxes", "Expenses"),
    "6100": ("Rent", "Expenses"),
    "6110": ("Utilities", "Expenses"),
    "6120": ("Cleaning", "Expenses"),
    "6130": ("Repairs and maintenance", "Expenses"),
    "6200": ("Insurance", "Expenses"),
    "6300": ("Vehicle expenses", "Expenses"),
    "6400": ("Advertising", "Expenses"),
    "6500": ("Packaging", "Expenses"),
    "6600": ("Office supplies", "Expenses"),
    "6700": ("Legal and professional fees", "Expenses"),
    "6900": ("Prior-period adjustments", "Expenses"),
}

SOURCE_TO_TARGET: dict[str, str] = {
    "1000": "1000",
    "1100": "1010",  # Bank (Postbank)  \  merged
    "1200": "1010",  # Bank             /
    "1400": "1200",
    "1576": "1350",
    "0980": "1400",
    "1600": "2000",
    "1776": "2200",
    "1700": "2400",
    "8400": "4000",
    "3400": "5000",
    "4100": "6000",  # Wages and salaries \  merged
    "4120": "6000",  # Salaries           /
    "4130": "6010",
    "4210": "6100",
    "4240": "6110",
    "4250": "6120",
    "4260": "6130",
    "4360": "6200",
    "4580": "6300",
    "4600": "6400",
    "4710": "6500",
    "4930": "6600",
    "4950": "6700",
    "2020": "6900",
}

OBE = "3000"
RETAINED = "3200"

# Plausible wrong mappings a converter makes (used by the fault simulator only).
WRONG_SIBLING: dict[str, list[str]] = {
    "1000": ["1010"], "1010": ["1000"],
    "1350": ["2200"], "2200": ["1350"],
    "4000": ["4900"], "5000": ["6500"],
    "2000": ["2400"], "1200": ["1400"],
    "6000": ["6010"], "6010": ["6000"],
    "6100": ["6110"], "6110": ["6100"], "6120": ["6130"], "6130": ["6120"],
    "6300": ["6600"], "6400": ["6600"], "6500": ["5000"], "6600": ["6500"],
    "6700": ["6600"], "6200": ["6700"], "6900": ["6700"], "2400": ["2000"],
    "1400": ["1200"],
}

PNL_TYPES = {"Income", "Expenses"}


def name(acct: str) -> str:
    return TARGET_CHART.get(acct, (acct, ""))[0]


def acct_type(acct: str) -> str:
    return TARGET_CHART.get(acct, ("", "Assets"))[1]


def label(acct: str) -> str:
    return f"{acct} {name(acct)}"


def check_mapping(source_accounts: set[str]) -> list[str]:
    """Source accounts with no mapping (a conversion would fail on these)."""
    return sorted(a for a in source_accounts if a not in SOURCE_TO_TARGET)
