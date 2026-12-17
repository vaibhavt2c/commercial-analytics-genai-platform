from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from cagip.db import invoices, suppliers, transactions, write_rows

DEPARTMENTS = [
    "Customer Operations", "Technology", "Marketing", "People & Culture",
    "Finance", "Legal", "Product", "Sales", "Facilities", "Data & Analytics",
]
CATEGORIES = [
    "Technology", "Travel", "Professional Services", "Facilities",
    "Marketing", "Office Supplies", "Logistics", "Telecommunications",
]
SUPPLIER_TYPES = ["Technology", "Consulting", "Travel", "Facilities", "Logistics", "Marketing"]
COUNTRIES = ["United States", "Canada", "United Kingdom", "Ireland", "Germany"]


def build_synthetic_data(seed: int = 42, supplier_count: int = 90, transaction_count: int = 14_000,
                         invoice_count: int = 2_400, today: date | None = None) -> dict[str, pd.DataFrame]:
    """Create reproducible demonstration data with explicitly planted review scenarios."""
    rng = np.random.default_rng(seed)
    today = today or date.today()
    month_anchor = pd.Timestamp(today.replace(day=1)) - pd.DateOffset(months=23)
    start = month_anchor.normalize()

    supplier_ids = [f"SUP-{i:04d}" for i in range(1, supplier_count + 1)]
    supplier_frame = pd.DataFrame({
        "supplier_id": supplier_ids,
        "supplier_name": [f"{name} {suffix}" for name, suffix in zip(
            rng.choice(["Northstar", "Cedar", "Summit", "Harbor", "Pioneer", "Brightline", "Atlas", "Evergreen"], supplier_count),
            rng.choice(["Systems", "Group", "Services", "Supply", "Partners", "Works"], supplier_count),
        )],
        "supplier_category": rng.choice(SUPPLIER_TYPES, supplier_count),
        "country": rng.choice(COUNTRIES, supplier_count, p=[.68, .12, .1, .05, .05]),
        "supplier_status": rng.choice(["Active", "Active", "Active", "Under review"], supplier_count),
    })

    # Zipf-like weights deliberately concentrate purchasing among a small supplier cohort.
    supplier_weights = 1 / np.arange(1, supplier_count + 1) ** 1.15
    supplier_weights /= supplier_weights.sum()
    elapsed_days = (pd.Timestamp(today) - start).days
    raw_days = rng.integers(0, max(elapsed_days, 1) + 1, transaction_count)
    tx_dates = (start + pd.to_timedelta(raw_days, unit="D")).date
    tx_months = np.asarray(pd.DatetimeIndex(pd.to_datetime(tx_dates)).month)
    seasonality = np.choose(tx_months - 1, [0.91, .88, .94, 1.02, 1.08, 1.13, 1.04, 1.0, 1.06, 1.13, 1.24, 1.39])
    growth = 1 + raw_days / 730 * .16
    amount = np.asarray(rng.lognormal(mean=6.05, sigma=.82, size=transaction_count) * seasonality * growth, dtype=float)
    supplier_ix = rng.choice(supplier_count, transaction_count, p=supplier_weights)
    categories = rng.choice(CATEGORIES, transaction_count, p=[.22, .18, .16, .12, .1, .08, .08, .06])
    periods = pd.PeriodIndex(pd.to_datetime(tx_dates), freq="M")
    spike_period = pd.Timestamp(today).to_period("M") - 5
    category_pulse = (periods == spike_period) & (categories == "Travel")
    amount[category_pulse] *= 2.3
    departments = rng.choice(DEPARTMENTS, transaction_count)
    tx_ids = [f"TX-{i:07d}" for i in range(1, transaction_count + 1)]
    # A short, known scenario adds six material outliers to otherwise ordinary spend.
    planted_indices = rng.choice(transaction_count, min(6, transaction_count), replace=False)
    amount[planted_indices] = rng.uniform(27_500, 48_000, len(planted_indices))
    tx_frame = pd.DataFrame({
        "transaction_id": tx_ids,
        "transaction_date": [d.isoformat() for d in tx_dates],
        "supplier_id": [supplier_ids[i] for i in supplier_ix],
        "department": departments,
        "category": categories,
        "amount": np.round(amount, 2),
        "currency": "USD",
        "transaction_status": rng.choice(["Posted", "Posted", "Posted", "Reversed"], transaction_count),
    })

    invoice_dates = pd.to_datetime(start) + pd.to_timedelta(rng.integers(0, 700, invoice_count), unit="D")
    invoice_amounts = np.round(rng.lognormal(7.5, .82, invoice_count), 2)
    due_offsets = rng.integers(20, 46, invoice_count)
    due_dates = invoice_dates + pd.to_timedelta(due_offsets, unit="D")
    paid_flags = rng.random(invoice_count) < .72
    statuses = np.where(paid_flags, "Paid", np.where(due_dates.date < today, "Overdue", "Open"))
    payment_offsets = rng.integers(15, 66, invoice_count)
    payment_dates = invoice_dates + pd.to_timedelta(payment_offsets, unit="D")
    payment_dates = np.where(statuses == "Paid", payment_dates.astype(str), None)
    if paid_flags.any():
        payment_dates[paid_flags] = np.minimum(payment_dates[paid_flags], today.isoformat())
    paid_indices = np.flatnonzero(statuses == "Paid")
    eligible_late = paid_indices[due_dates[paid_indices].date < today - timedelta(days=36)] if len(paid_indices) else []
    planted_late = rng.choice(eligible_late, min(120, len(eligible_late)), replace=False) if len(eligible_late) else []
    if len(planted_late):
        late_offsets = rng.integers(8, 36, len(planted_late))
        payment_dates[planted_late] = (due_dates[planted_late] + pd.to_timedelta(late_offsets, unit="D")).strftime("%Y-%m-%d")
    inv_supplier_ix = rng.choice(supplier_count, invoice_count, p=supplier_weights)
    inv_ids = [f"INV-{i:06d}" for i in range(1, invoice_count + 1)]
    inv_numbers = [f"AC-{int(n):07d}" for n in rng.integers(1000000, 9999999, invoice_count)]
    # Plant duplicate invoice numbers on the same supplier to make review behavior testable.
    duplicate_ix = list(range(min(8, invoice_count // 2)))
    for offset, ix in enumerate(duplicate_ix):
        source = ix + max(20, invoice_count // 3)
        if source < invoice_count:
            inv_numbers[source] = inv_numbers[ix]
            inv_supplier_ix[source] = inv_supplier_ix[ix]
    inv_frame = pd.DataFrame({
        "invoice_id": inv_ids,
        "invoice_number": inv_numbers,
        "supplier_id": [supplier_ids[i] for i in inv_supplier_ix],
        "department": rng.choice(DEPARTMENTS, invoice_count),
        "invoice_date": invoice_dates.strftime("%Y-%m-%d"),
        "due_date": due_dates.strftime("%Y-%m-%d"),
        "invoice_amount": invoice_amounts,
        "invoice_status": statuses,
        "payment_date": payment_dates,
        "processing_days": rng.integers(1, 16, invoice_count),
    })

    # Include two deliberately incomplete supplier records for quality monitoring.
    if supplier_count >= 2:
        supplier_frame.loc[0, "country"] = None
        supplier_frame.loc[1, "supplier_category"] = None
    return {"suppliers": supplier_frame, "transactions": tx_frame, "invoices": inv_frame}


def seed_database(force: bool = False, seed: int = 42) -> dict[str, int]:
    from cagip.db import init_db, row_count

    init_db()
    if not force and row_count(transactions) > 0:
        return {"suppliers": row_count(suppliers), "transactions": row_count(transactions), "invoices": row_count(invoices)}
    data = build_synthetic_data(seed=seed)
    for key, table in (("suppliers", suppliers), ("transactions", transactions), ("invoices", invoices)):
        rows = data[key].where(pd.notna(data[key]), None).to_dict(orient="records")
        write_rows(table, rows, replace=True)
    return {name: len(frame) for name, frame in data.items()}
