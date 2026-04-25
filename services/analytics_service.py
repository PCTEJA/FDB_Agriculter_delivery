"""
services/analytics_service.py — Farmer Analytics Engine
=========================================================
Provides all KPI, chart, and alert data for the farmer analytics page.

BUG FIXED (HTTP 500 on /farmer/api/analytics):
  get_revenue_by_category() had a malformed SQLAlchemy query:
    db.session.query(Category.name, ...)
      .join(OrderItem, ...)          # joins through Product
      .join(Category, ...)           # BUT Category is already the root entity!
  SQLAlchemy emitted:
    FROM categories JOIN ... JOIN categories, products
  which is invalid SQL — categories appeared twice and products was
  comma-joined rather than properly joined.

  FIX: Start the query from Product (the central entity that connects
  all three tables), then join outward to OrderItem, VendorOrder, and
  Category — no ambiguous FROM clause.
"""

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone, date
from typing import Optional

from sqlalchemy import func

from utils import utcnow

log = logging.getLogger(__name__)

LOW_STOCK_THRESHOLD = 10.0


# ── Date helpers ──────────────────────────────────────────────────────────────

def _date_range(days: int):
    end   = utcnow()
    start = end - timedelta(days=days)
    return start, end


def _day_labels(start: datetime, end: datetime):
    labels = []
    cur = start.date()
    while cur <= end.date():
        labels.append(cur.strftime('%b %d'))
        cur += timedelta(days=1)
    return labels


# ── KPI summary ───────────────────────────────────────────────────────────────

def get_kpi_summary(profile_id: str, days: int = 30) -> dict:
    from models import db, VendorOrder, OrderStatus, Product

    start, end = _date_range(days)

    vorders = (VendorOrder.query
               .filter(VendorOrder.farmer_profile_id == profile_id,
                       VendorOrder.created_at >= start)
               .all())

    delivered_status = OrderStatus.query.filter_by(name='Delivered').first()
    delivered_id     = delivered_status.status_id if delivered_status else None

    total_revenue = 0.0
    completed = cancelled = pending = 0
    total_items = 0.0

    for vo in vorders:
        status_name = vo.current_status.name
        if vo.current_status_id == delivered_id:
            total_revenue += float(vo.subtotal or 0)
            completed     += 1
        if status_name == 'Cancelled':
            cancelled += 1
        if status_name == 'Pending':
            pending += 1
        for item in vo.order_items:
            total_items += float(item.quantity_ordered)

    avg_order_value = (total_revenue / completed) if completed > 0 else 0.0

    # Previous period for % change
    prev_start  = start - timedelta(days=days)
    prev_orders = VendorOrder.query.filter(
        VendorOrder.farmer_profile_id  == profile_id,
        VendorOrder.current_status_id  == delivered_id,
        VendorOrder.created_at         >= prev_start,
        VendorOrder.created_at         <  start,
    ).all()
    prev_revenue = sum(float(v.subtotal or 0) for v in prev_orders)

    revenue_change_pct = (
        ((total_revenue - prev_revenue) / prev_revenue * 100)
        if prev_revenue > 0
        else (100.0 if total_revenue > 0 else 0.0)
    )

    active_products = Product.query.filter_by(
        farmer_profile_id=profile_id, is_active=True
    ).count()

    return {
        'total_revenue':       round(total_revenue, 2),
        'total_orders':        len(vorders),
        'completed_orders':    completed,
        'cancelled_orders':    cancelled,
        'pending_orders':      pending,
        'avg_order_value':     round(avg_order_value, 2),
        'total_items_sold':    round(total_items, 1),
        'active_products':     active_products,
        'revenue_change_pct':  round(revenue_change_pct, 1),
        'period_days':         days,
    }


# ── Revenue trend (day-by-day) ────────────────────────────────────────────────

def get_revenue_trend(profile_id: str, days: int = 30) -> dict:
    from models import db, VendorOrder, OrderStatus

    start, end = _date_range(days)
    labels     = _day_labels(start, end)
    daily      = defaultdict(float)

    delivered_status = OrderStatus.query.filter_by(name='Delivered').first()
    if not delivered_status:
        return {'labels': labels, 'values': [0]*len(labels), 'cumulative': [0]*len(labels)}

    rows = (
        db.session.query(
            func.date(VendorOrder.created_at).label('day'),
            func.sum(VendorOrder.subtotal).label('revenue'),
        )
        .filter(
            VendorOrder.farmer_profile_id == profile_id,
            VendorOrder.current_status_id == delivered_status.status_id,
            VendorOrder.created_at        >= start,
        )
        .group_by(func.date(VendorOrder.created_at))
        .all()
    )

    for row in rows:
        # row.day may be a date object or a string depending on SQLite vs MySQL
        if hasattr(row.day, 'strftime'):
            day_str = row.day.strftime('%b %d')
        else:
            try:
                day_str = datetime.strptime(str(row.day), '%Y-%m-%d').strftime('%b %d')
            except Exception:
                day_str = str(row.day)
        daily[day_str] = float(row.revenue or 0)

    values     = [round(daily.get(lbl, 0.0), 2) for lbl in labels]
    cumulative = []
    running    = 0.0
    for v in values:
        running += v
        cumulative.append(round(running, 2))

    return {'labels': labels, 'values': values, 'cumulative': cumulative}


# ── Revenue by category ───────────────────────────────────────────────────────
#
# ORIGINAL BROKEN QUERY:
#   db.session.query(Category.name, func.sum(...))
#     .join(OrderItem, OrderItem.product_id == Product.product_id)
#     .join(VendorOrder, ...)
#     .join(Category, Category.category_id == Product.category_id)
#
# SQLAlchemy starts the FROM clause with 'categories' (the first entity in
# query()), then tries to join 'categories' again → invalid SQL.
#
# FIX: Start the query from Product (the central entity), join outward.

def get_revenue_by_category(profile_id: str, days: int = 30) -> dict:
    from models import db, Product, OrderItem, VendorOrder, Category, OrderStatus

    start, _ = _date_range(days)

    delivered_status = OrderStatus.query.filter_by(name='Delivered').first()
    if not delivered_status:
        return {'labels': [], 'values': []}

    # ── Corrected query: Product is the root entity ───────────────────────────
    rows = (
        db.session.query(
            Category.name,
            func.sum(
                OrderItem.quantity_ordered * OrderItem.price_at_purchase
            ).label('revenue'),
        )
        # Start FROM products, join to order_items, vendor_orders, categories
        .select_from(Product)
        .join(OrderItem,  OrderItem.product_id        == Product.product_id)
        .join(VendorOrder, VendorOrder.vendor_order_id == OrderItem.vendor_order_id)
        .join(Category,   Category.category_id        == Product.category_id)
        .filter(
            Product.farmer_profile_id     == profile_id,
            VendorOrder.current_status_id == delivered_status.status_id,
            VendorOrder.created_at        >= start,
        )
        .group_by(Category.name)
        .order_by(
            func.sum(OrderItem.quantity_ordered * OrderItem.price_at_purchase).desc()
        )
        .all()
    )

    return {
        'labels': [r.name for r in rows],
        'values': [round(float(r.revenue or 0), 2) for r in rows],
    }


# ── Top products ──────────────────────────────────────────────────────────────

def get_top_products(profile_id: str, days: int = 30, limit: int = 8) -> list:
    from models import db, Product, OrderItem, VendorOrder

    start, _ = _date_range(days)

    rows = (
        db.session.query(
            Product.name,
            Product.unit_type,
            func.sum(OrderItem.quantity_ordered).label('units'),
            func.sum(
                OrderItem.quantity_ordered * OrderItem.price_at_purchase
            ).label('revenue'),
        )
        .select_from(Product)
        .join(OrderItem,   OrderItem.product_id        == Product.product_id)
        .join(VendorOrder, VendorOrder.vendor_order_id == OrderItem.vendor_order_id)
        .filter(
            Product.farmer_profile_id == profile_id,
            VendorOrder.created_at    >= start,
        )
        .group_by(Product.name, Product.unit_type)
        .order_by(
            func.sum(OrderItem.quantity_ordered * OrderItem.price_at_purchase).desc()
        )
        .limit(limit)
        .all()
    )

    return [
        {
            'name':       r.name,
            'unit':       r.unit_type,
            'units_sold': round(float(r.units   or 0), 1),
            'revenue':    round(float(r.revenue or 0), 2),
        }
        for r in rows
    ]


# ── Order status breakdown ────────────────────────────────────────────────────

def get_order_status_breakdown(profile_id: str, days: int = 30) -> dict:
    from models import db, VendorOrder, OrderStatus

    start, _ = _date_range(days)

    rows = (
        db.session.query(
            OrderStatus.name,
            func.count(VendorOrder.vendor_order_id).label('cnt'),
        )
        .select_from(VendorOrder)
        .join(OrderStatus, OrderStatus.status_id == VendorOrder.current_status_id)
        .filter(
            VendorOrder.farmer_profile_id == profile_id,
            VendorOrder.created_at        >= start,
        )
        .group_by(OrderStatus.name)
        .all()
    )

    STATUS_ORDER = ['Pending', 'Accepted', 'Shipped', 'Delivered', 'Cancelled', 'Rejected']
    order_map    = {r.name: int(r.cnt) for r in rows}
    labels       = [s for s in STATUS_ORDER if s in order_map]
    values       = [order_map[s] for s in labels]

    return {'labels': labels, 'values': values}


# ── Inventory / stock timeline ────────────────────────────────────────────────

def get_stock_timeline(profile_id: str, days: int = 30) -> dict:
    from models import db, InventoryLog, Product

    start, end = _date_range(days)
    labels      = _day_labels(start, end)

    harvest_by_day  = defaultdict(float)
    ordered_by_day  = defaultdict(float)
    spoilage_by_day = defaultdict(float)

    logs = (
        InventoryLog.query
        .join(Product, Product.product_id == InventoryLog.product_id)
        .filter(
            Product.farmer_profile_id == profile_id,
            InventoryLog.created_at   >= start,
        )
        .all()
    )

    for entry in logs:
        day_str = entry.created_at.strftime('%b %d')
        amt     = float(entry.change_amount)
        if entry.reason == 'HARVEST':
            harvest_by_day[day_str]  += amt
        elif entry.reason == 'ORDER':
            ordered_by_day[day_str]  += abs(amt)
        elif entry.reason == 'SPOILAGE':
            spoilage_by_day[day_str] += abs(amt)

    return {
        'labels':   labels,
        'harvest':  [round(harvest_by_day.get(l,  0.0), 1) for l in labels],
        'ordered':  [round(ordered_by_day.get(l,  0.0), 1) for l in labels],
        'spoilage': [round(spoilage_by_day.get(l, 0.0), 1) for l in labels],
    }


# ── Low stock alerts ──────────────────────────────────────────────────────────

def get_low_stock_alerts(profile_id: str, threshold: float = LOW_STOCK_THRESHOLD) -> list:
    from models import Product

    products = (
        Product.query
        .filter(
            Product.farmer_profile_id      == profile_id,
            Product.is_active              == True,
            Product.current_stock_quantity <= threshold,
        )
        .order_by(Product.current_stock_quantity.asc())
        .all()
    )

    return [
        {
            'product_id': p.product_id,
            'name':       p.name,
            'stock':      float(p.current_stock_quantity),
            'unit':       p.unit_type,
            'price':      float(p.price_per_unit),
            'threshold':  threshold,
            'urgency':    'critical' if p.current_stock_quantity == 0 else 'low',
        }
        for p in products
    ]


# ── Weekly revenue comparison ─────────────────────────────────────────────────

def get_weekly_comparison(profile_id: str) -> dict:
    from models import VendorOrder, OrderStatus

    now        = utcnow()
    week_start = now - timedelta(days=7)
    prev_start = now - timedelta(days=14)

    delivered_status = OrderStatus.query.filter_by(name='Delivered').first()
    if not delivered_status:
        return {'this_week': 0, 'last_week': 0, 'change_pct': 0}

    def _revenue(start, end):
        rows = VendorOrder.query.filter(
            VendorOrder.farmer_profile_id == profile_id,
            VendorOrder.current_status_id == delivered_status.status_id,
            VendorOrder.created_at        >= start,
            VendorOrder.created_at        <  end,
        ).all()
        return sum(float(v.subtotal or 0) for v in rows)

    this_week = _revenue(week_start, now)
    last_week = _revenue(prev_start, week_start)
    change    = (
        ((this_week - last_week) / last_week * 100)
        if last_week > 0
        else (100.0 if this_week > 0 else 0.0)
    )

    return {
        'this_week':  round(this_week, 2),
        'last_week':  round(last_week, 2),
        'change_pct': round(change, 1),
    }


# ── Full analytics payload ────────────────────────────────────────────────────

def get_full_analytics(profile_id: str, days: int = 30) -> dict:
    """Single call that powers /farmer/api/analytics — used by Chart.js."""
    return {
        'kpis':             get_kpi_summary(profile_id, days),
        'revenue_trend':    get_revenue_trend(profile_id, days),
        'category_revenue': get_revenue_by_category(profile_id, days),
        'top_products':     get_top_products(profile_id, days),
        'order_statuses':   get_order_status_breakdown(profile_id, days),
        'stock_timeline':   get_stock_timeline(profile_id, days),
        'low_stock':        get_low_stock_alerts(profile_id),
        'weekly':           get_weekly_comparison(profile_id),
        'period_days':      days,
        'generated_at':     utcnow().isoformat(),
    }
