"""
seed.py — AgriDirect Database Seeder
Team: Code Green Collective

Run:  python seed.py
Drops and recreates all tables, then inserts full mockup data.

Credentials seeded (all passwords are: Password123!):
  Admin  → admin@agridirect.com
  Farmer → pooja@greenvalley.farm  (Green Valley Organic Farm)
  Farmer → ravi@sunrisefarm.com    (Sunrise Heritage Farm)
  Buyer  → teja@buyer.com
  Buyer  → meera@buyer.com
"""

from app import create_app
from utils import utcnow
from models import (
    db, User, Role, FarmerProfile, Category, Product,
    InventoryLog, MasterOrder, VendorOrder, OrderItem,
    OrderStatus, FraudAlert
)
from datetime import datetime, timedelta
import uuid

app = create_app('development')


def seed():
    with app.app_context():
        print("⚙️  Dropping all tables…")
        db.drop_all()
        print("⚙️  Creating all tables…")
        db.create_all()

        # ── Roles ──────────────────────────────────────────────────────────
        print("🌱 Seeding roles…")
        role_admin  = Role(role_id=1, name='Admin')
        role_farmer = Role(role_id=2, name='Farmer')
        role_buyer  = Role(role_id=3, name='Buyer')
        db.session.add_all([role_admin, role_farmer, role_buyer])
        db.session.commit()

        # ── Order Statuses ─────────────────────────────────────────────────
        print("🌱 Seeding order statuses…")
        statuses = [
            OrderStatus(status_id=1, name='Pending'),
            OrderStatus(status_id=2, name='Accepted'),
            OrderStatus(status_id=3, name='Shipped'),
            OrderStatus(status_id=4, name='Delivered'),
            OrderStatus(status_id=5, name='Cancelled'),
            OrderStatus(status_id=6, name='Rejected'),
        ]
        db.session.add_all(statuses)
        db.session.commit()

        # ── Categories ─────────────────────────────────────────────────────
        print("🌱 Seeding categories…")
        cat_veg    = Category(category_id=1, name='Vegetables',       slug='vegetables',       icon='🥕', parent_id=None)
        cat_fruit  = Category(category_id=2, name='Fruits',           slug='fruits',           icon='🍎', parent_id=None)
        cat_grain  = Category(category_id=3, name='Grains & Cereals', slug='grains',           icon='🌾', parent_id=None)
        cat_dairy  = Category(category_id=4, name='Dairy & Eggs',     slug='dairy-eggs',       icon='🥛', parent_id=None)
        cat_herb   = Category(category_id=5, name='Herbs & Spices',   slug='herbs-spices',     icon='🌿', parent_id=None)
        cat_root   = Category(category_id=6, name='Root Vegetables',  slug='root-vegetables',  icon='🥔', parent_id=1)
        cat_leafy  = Category(category_id=7, name='Leafy Greens',     slug='leafy-greens',     icon='🥬', parent_id=1)
        db.session.add_all([cat_veg, cat_fruit, cat_grain, cat_dairy, cat_herb, cat_root, cat_leafy])
        db.session.commit()

        # ── Admin User ─────────────────────────────────────────────────────
        print("🌱 Seeding admin user…")
        admin = User(
            user_id='11111111-0000-0000-0000-000000000001',
            email='pctejaking55@gmail.com',
            full_name='Platform Admin',
            phone_number='+10000000001',
            is_active=True,
            is_email_verified=True,
        )
        admin.set_password('3127pcK@123')
        admin.roles.append(role_admin)
        db.session.add(admin)

        # ── Farmer 1: Pooja ────────────────────────────────────────────────
        print("🌱 Seeding Farmer Pooja…")
        pooja = User(
            user_id='22222222-0000-0000-0000-000000000001',
            email='pooja@greenvalley.farm',
            full_name='Pooja Sharma',
            phone_number='+19402394001',
            is_active=True,
            is_email_verified=True,
        )
        pooja.set_password('Password123!')
        pooja.roles.append(role_farmer)
        db.session.add(pooja)
        db.session.flush()

        fp_pooja = FarmerProfile(
            profile_id='fp-pooja-0000-0000-0000-000000000001',
            user=pooja,
            farm_name='Green Valley Organic Farm',
            address_text='3421 Valley Road, Denton, TX 76201',
            latitude=33.2148,
            longitude=-97.1331,
            is_accepting_orders=True,
            rating_avg=4.7,
            bio='Family-owned organic farm in Denton County. We grow certified organic vegetables, fruits and herbs without pesticides.',
            profile_image_url='https://images.unsplash.com/photo-1500937386664-56d1dfef3854?w=300&h=300&fit=crop',
            is_profile_complete=True
        )
        db.session.add(fp_pooja)

        # ── Farmer 2: Ravi ─────────────────────────────────────────────────
        print("🌱 Seeding Farmer Ravi…")
        ravi = User(
            user_id='22222222-0000-0000-0000-000000000002',
            email='ravi@sunrisefarm.com',
            full_name='Ravi Kumar',
            phone_number='+19452098001',
            is_active=True,
            is_email_verified=True,
        )
        ravi.set_password('Password123!')
        ravi.roles.append(role_farmer)
        db.session.add(ravi)
        db.session.flush()

        fp_ravi = FarmerProfile(
            profile_id='fp-ravi-00000-0000-0000-000000000002',
            user=ravi,
            farm_name='Sunrise Heritage Farm',
            address_text='7890 Sunrise Blvd, Lewisville, TX 75067',
            latitude=33.0462,
            longitude=-97.0072,
            is_accepting_orders=True,
            rating_avg=4.4,
            bio='Third-generation farm specializing in heirloom tomatoes, sweet corn and stone fruits.',
            profile_image_url='https://images.unsplash.com/photo-1464226184884-fa280b87c399?w=300&h=300&fit=crop',
            is_profile_complete=True
        )
        db.session.add(fp_ravi)

        # ── Farmer 3: Lakshmi (paused) ─────────────────────────────────────
        print("🌱 Seeding Farmer Lakshmi (paused)…")
        lakshmi = User(
            user_id='22222222-0000-0000-0000-000000000003',
            email='lakshmi@hilltopmango.farm',
            full_name='Lakshmi Nair',
            phone_number='+19403906001',
            is_active=True,
            is_email_verified=True,
        )
        lakshmi.set_password('Password123!')
        lakshmi.roles.append(role_farmer)
        db.session.add(lakshmi)
        db.session.flush()

        fp_lakshmi = FarmerProfile(
            profile_id='fp-lakshmi-000-0000-0000-000000000003',
            user=lakshmi,
            farm_name='Hilltop Mango Grove',
            address_text='101 Hill Rd, Frisco, TX 75034',
            latitude=33.1506,
            longitude=-96.8236,
            is_accepting_orders=False,   # ← paused
            rating_avg=4.1,
            bio='Specializing in Alphonso and Kesar mangoes, plus tropical fruits.',
            is_profile_complete=True
        )
        db.session.add(fp_lakshmi)
        db.session.commit()

        # ── Products — Pooja's Farm ────────────────────────────────────────
        print("🌱 Seeding products for Pooja…")
        products_pooja = [
            Product(
                product_id='prod-pooja-001-0000-0000-000000000001',
                farmer_profile_id=fp_pooja.profile_id,
                category_id=cat_veg.category_id,
                name='Organic Roma Tomatoes',
                description='Sun-ripened Roma tomatoes grown without pesticides. Perfect for sauces, salads and cooking. Harvested fresh this week.',
                price_per_unit=3.50,
                unit_type='kg',
                current_stock_quantity=120.0,
                image_url='https://images.unsplash.com/photo-1592924357228-91a4daadcfea?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-pooja-002-0000-0000-000000000002',
                farmer_profile_id=fp_pooja.profile_id,
                category_id=cat_root.category_id,
                name='Baby Potatoes',
                description='Tender baby potatoes, great for roasting. Grown in well-composted soil for a rich, buttery flavour.',
                price_per_unit=2.75,
                unit_type='kg',
                current_stock_quantity=80.0,
                image_url='https://images.unsplash.com/photo-1518977676601-b53f82aba655?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-pooja-003-0000-0000-000000000003',
                farmer_profile_id=fp_pooja.profile_id,
                category_id=cat_leafy.category_id,
                name='Fresh Spinach Bunch',
                description='Crisp, dark-green spinach. Rich in iron and vitamins. Harvested in the early morning for maximum freshness.',
                price_per_unit=1.80,
                unit_type='bunch',
                current_stock_quantity=50.0,
                image_url='https://images.unsplash.com/photo-1576045057995-568f588f82fb?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-pooja-004-0000-0000-000000000004',
                farmer_profile_id=fp_pooja.profile_id,
                category_id=cat_herb.category_id,
                name='Coriander (Cilantro)',
                description='Fresh, aromatic coriander leaves. Perfect for chutneys, garnishes, and Indian cooking.',
                price_per_unit=0.90,
                unit_type='bunch',
                current_stock_quantity=35.0,
                image_url='https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-pooja-005-0000-0000-000000000005',
                farmer_profile_id=fp_pooja.profile_id,
                category_id=cat_veg.category_id,
                name='Green Bell Peppers',
                description='Firm, vibrant green peppers. Sweet and crunchy with no bitterness.',
                price_per_unit=4.20,
                unit_type='kg',
                current_stock_quantity=0.0,   # out of stock
                image_url='https://images.unsplash.com/photo-1563565375-f3fdfdbefa83?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-pooja-006-0000-0000-000000000006',
                farmer_profile_id=fp_pooja.profile_id,
                category_id=cat_veg.category_id,
                name='Zucchini (Soft Delete Demo)',
                description='This product has been soft-deleted and should NOT appear in search.',
                price_per_unit=2.00,
                unit_type='kg',
                current_stock_quantity=10.0,
                image_url='',
                is_active=False   # ← soft-deleted
            ),
        ]
        db.session.add_all(products_pooja)

        # ── Products — Ravi's Farm ─────────────────────────────────────────
        print("🌱 Seeding products for Ravi…")
        products_ravi = [
            Product(
                product_id='prod-ravi-0001-0000-0000-000000000001',
                farmer_profile_id=fp_ravi.profile_id,
                category_id=cat_fruit.category_id,
                name='Heirloom Red Apples',
                description='Old-variety red apples with rich, complex flavour. Picked at peak ripeness. No wax coating.',
                price_per_unit=5.00,
                unit_type='kg',
                current_stock_quantity=60.0,
                image_url='https://images.unsplash.com/photo-1567306226416-28f0efdc88ce?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-ravi-0002-0000-0000-000000000002',
                farmer_profile_id=fp_ravi.profile_id,
                category_id=cat_veg.category_id,
                name='Sweet Corn',
                description='Freshly picked sweet corn. Naturally sugary, perfect grilled or boiled. Available by the piece.',
                price_per_unit=0.60,
                unit_type='piece',
                current_stock_quantity=200.0,
                image_url='https://images.unsplash.com/photo-1551754655-cd27e38d2076?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-ravi-0003-0000-0000-000000000003',
                farmer_profile_id=fp_ravi.profile_id,
                category_id=cat_root.category_id,
                name='Organic Carrots',
                description='Sweet, crunchy carrots. Harvested young for tenderness. Great for juicing and snacking.',
                price_per_unit=2.20,
                unit_type='kg',
                current_stock_quantity=90.0,
                image_url='https://images.unsplash.com/photo-1598170845058-32b9d6a5da37?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-ravi-0004-0000-0000-000000000004',
                farmer_profile_id=fp_ravi.profile_id,
                category_id=cat_grain.category_id,
                name='Whole Wheat (Stone Ground)',
                description='Locally grown, stone-ground whole wheat. Nutty flavour. Perfect for bread baking.',
                price_per_unit=1.50,
                unit_type='kg',
                current_stock_quantity=300.0,
                image_url='https://images.unsplash.com/photo-1536304929831-ee1ca9d44906?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
            Product(
                product_id='prod-ravi-0005-0000-0000-000000000005',
                farmer_profile_id=fp_ravi.profile_id,
                category_id=cat_dairy.category_id,
                name='Free-Range Eggs (Dozen)',
                description='Farm-fresh eggs from free-range hens. Bright orange yolks. Collected daily.',
                price_per_unit=4.80,
                unit_type='box',
                current_stock_quantity=25.0,
                image_url='https://images.unsplash.com/photo-1569288052389-dac9b01ac769?w=400&h=300&fit=crop&q=80',
                is_active=True
            ),
        ]
        db.session.add_all(products_ravi)

        # ── Products — Lakshmi's Farm (paused, shouldn't appear) ───────────
        lak_product = Product(
            product_id='prod-lak-0001-0000-0000-000000000001',
            farmer_profile_id=fp_lakshmi.profile_id,
            category_id=cat_fruit.category_id,
            name='Alphonso Mangoes',
            description='The king of mangoes. Intensely sweet and aromatic.',
            price_per_unit=8.00,
            unit_type='kg',
            current_stock_quantity=40.0,
            image_url='https://images.unsplash.com/photo-1553279768-865429fa0078?w=400&h=300&fit=crop&q=80',
            is_active=True
        )
        db.session.add(lak_product)
        db.session.commit()

        # ── Inventory Logs ─────────────────────────────────────────────────
        print("🌱 Seeding inventory logs…")
        logs = []
        for p in products_pooja[:5] + products_ravi:
            logs.append(InventoryLog(
                product_id=p.product_id,
                change_amount=p.current_stock_quantity,
                reason='HARVEST',
                created_at=utcnow() - timedelta(days=3)
            ))
        # Spoilage example
        logs.append(InventoryLog(
            product_id='prod-pooja-003-0000-0000-000000000003',
            change_amount=-5.0,
            reason='SPOILAGE',
            created_at=utcnow() - timedelta(hours=12)
        ))
        db.session.add_all(logs)
        db.session.commit()

        # ── Buyers ─────────────────────────────────────────────────────────
        print("🌱 Seeding buyer Teja…")
        teja = User(
            user_id='33333333-0000-0000-0000-000000000001',
            email='teja@buyer.com',
            full_name='Teja Reddy',
            phone_number='+19402394143',
            is_active=True,
            is_email_verified=True,
        )
        teja.set_password('Password123!')
        teja.roles.append(role_buyer)
        db.session.add(teja)

        print("🌱 Seeding buyer Meera…")
        meera = User(
            user_id='33333333-0000-0000-0000-000000000002',
            email='meera@buyer.com',
            full_name='Meera Patel',
            phone_number='+19452098604',
            is_active=True,
            is_email_verified=True,
        )
        meera.set_password('Password123!')
        meera.roles.append(role_buyer)
        db.session.add(meera)
        db.session.commit()

        # ── Sample Order — Teja buys from BOTH farms (split order demo) ────
        print("🌱 Seeding sample split order…")
        master = MasterOrder(
            master_order_id='mo-teja-demo-0000-0000-000000000001',
            buyer_user_id=teja.user_id,
            total_amount=24.50,
            payment_status='PAID',
            delivery_address='123 Main St, Denton, TX 76201',
            created_at=utcnow() - timedelta(days=1)
        )
        db.session.add(master)
        db.session.flush()

        # Vendor order for Pooja
        vo_pooja = VendorOrder(
            vendor_order_id='vo-pooja-demo-0000-0000-000000000001',
            master_order_id=master.master_order_id,
            farmer_profile_id=fp_pooja.profile_id,
            current_status_id=2,   # Accepted
            subtotal=10.00,
            created_at=utcnow() - timedelta(days=1)
        )
        db.session.add(vo_pooja)
        db.session.flush()

        oi1 = OrderItem(
            vendor_order_id=vo_pooja.vendor_order_id,
            product_id='prod-pooja-001-0000-0000-000000000001',
            quantity_ordered=2.0,
            price_at_purchase=3.50
        )
        oi2 = OrderItem(
            vendor_order_id=vo_pooja.vendor_order_id,
            product_id='prod-pooja-002-0000-0000-000000000002',
            quantity_ordered=1.0,
            price_at_purchase=2.75
        )

        # Vendor order for Ravi
        vo_ravi = VendorOrder(
            vendor_order_id='vo-ravi-demo-00000-0000-000000000002',
            master_order_id=master.master_order_id,
            farmer_profile_id=fp_ravi.profile_id,
            current_status_id=1,   # Pending
            subtotal=14.50,
            created_at=utcnow() - timedelta(days=1)
        )
        db.session.add(vo_ravi)
        db.session.flush()

        oi3 = OrderItem(
            vendor_order_id=vo_ravi.vendor_order_id,
            product_id='prod-ravi-0001-0000-0000-000000000001',
            quantity_ordered=2.0,
            price_at_purchase=5.00
        )
        oi4 = OrderItem(
            vendor_order_id=vo_ravi.vendor_order_id,
            product_id='prod-ravi-0002-0000-0000-000000000002',
            quantity_ordered=6.0,
            price_at_purchase=0.60
        )

        db.session.add_all([oi1, oi2, oi3, oi4])

        # Deduct stock for the seeded order
        for p_id, qty in [
            ('prod-pooja-001-0000-0000-000000000001', 2.0),
            ('prod-pooja-002-0000-0000-000000000002', 1.0),
            ('prod-ravi-0001-0000-0000-000000000001', 2.0),
            ('prod-ravi-0002-0000-0000-000000000002', 6.0),
        ]:
            p = db.session.get(Product, p_id)
            if p:
                p.current_stock_quantity = float(p.current_stock_quantity) - qty
                db.session.add(InventoryLog(
                    product_id=p_id,
                    change_amount=-qty,
                    reason='ORDER',
                    reference_id=master.master_order_id
                ))

        # ── Second order — Meera, completed ───────────────────────────────
        master2 = MasterOrder(
            master_order_id='mo-meera-demo-0000-0000-000000000002',
            buyer_user_id=meera.user_id,
            total_amount=19.20,
            payment_status='PAID',
            delivery_address='456 Oak Ave, Lewisville, TX 75067',
            created_at=utcnow() - timedelta(days=4)
        )
        db.session.add(master2)
        db.session.flush()

        vo_ravi2 = VendorOrder(
            vendor_order_id='vo-ravi-demo-00000-0000-000000000003',
            master_order_id=master2.master_order_id,
            farmer_profile_id=fp_ravi.profile_id,
            current_status_id=4,   # Delivered
            subtotal=19.20,
            created_at=utcnow() - timedelta(days=4)
        )
        db.session.add(vo_ravi2)
        db.session.flush()

        db.session.add_all([
            OrderItem(vendor_order_id=vo_ravi2.vendor_order_id,
                      product_id='prod-ravi-0003-0000-0000-000000000003',
                      quantity_ordered=4.0, price_at_purchase=2.20),
            OrderItem(vendor_order_id=vo_ravi2.vendor_order_id,
                      product_id='prod-ravi-0005-0000-0000-000000000005',
                      quantity_ordered=2.0, price_at_purchase=4.80),
        ])

        # ── Fraud Alert example ────────────────────────────────────────────
        print("🌱 Seeding fraud alert…")
        alert = FraudAlert(
            user_id=teja.user_id,
            alert_type='EXCESSIVE_LOGINS',
            description='User attempted login 7 times within 5 minutes from IP 203.0.113.42. Account temporarily locked.',
            is_resolved=False,
            created_at=utcnow() - timedelta(hours=2)
        )
        db.session.add(alert)

        db.session.commit()
        print("\n✅ Seed complete! Database is ready.\n")
        print("=" * 55)
        print("  MOCKUP ACCOUNTS (all passwords: Password123!)")
        print("=" * 55)
        print("  ADMIN   → admin@agridirect.com")
        print("  FARMER  → pooja@greenvalley.farm  (Green Valley)")
        print("  FARMER  → ravi@sunrisefarm.com    (Sunrise Heritage)")
        print("  FARMER  → lakshmi@hilltopmango.farm (PAUSED)")
        print("  BUYER   → teja@buyer.com")
        print("  BUYER   → meera@buyer.com")
        print("=" * 55)
        print("  Note: Email OTP is printed to the Flask console in dev mode.")
        print("=" * 55)


if __name__ == '__main__':
    seed()
