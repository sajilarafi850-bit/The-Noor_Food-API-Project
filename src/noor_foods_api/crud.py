from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from .models import (
    Category,
    CategoryCreate,
    City,
    Customer,
    DiscountCode,
    Order,
    OrderCreate,
    OrderItem,
    OrderStatus,
    OrderUpdate,
    Product,
    ProductCreate,
    ProductUpdate,
    Rider,
    Supplier,
    utc_now,
)


class OrderError(Exception):
    """An order request that breaks a business rule (stock, status, ...).

    main.py turns this into a JSON error with the given status code.
    """

    def __init__(self, detail: str, status_code: int = 409) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def get_category(session: Session, category_id: int):
    return session.get(Category, category_id)


def get_category_by_name(session: Session, name: str) -> Category | None:
    # Ignores capital letters, so "rice" and "Rice" count as the same name
    statement = select(Category).where(
        func.lower(col(Category.name)) == name.lower()
    )
    return session.exec(statement).first()


def list_categories(session: Session) -> list[Category]:
    statement = select(Category).order_by(col(Category.category_id))
    return list(session.exec(statement).all())


def create_category(session: Session, payload: CategoryCreate) -> Category:
    category = Category.model_validate(payload)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def list_products(
    session: Session,
    *,
    category_id: int | None = None,
    search: str | None = None,
    in_stock: bool | None = None,
    max_price: Decimal | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Product]:
    statement = select(Product)

    if category_id is not None:
        statement = statement.where(Product.category_id == category_id)
    if search is not None:
        statement = statement.where(col(Product.name).ilike(f"%{search}%"))
    if in_stock is True:
        statement = statement.where(Product.stock_quantity > 0)
    if in_stock is False:
        statement = statement.where(Product.stock_quantity == 0)

    if max_price is not None:
        statement = statement.where(Product.unit_price <= max_price)

    statement = (
        statement.order_by(col(Product.product_id)).offset(offset).limit(limit)
    )
    return list(session.exec(statement).all())


def get_product(session: Session, product_id: int) -> Product | None:
    return session.get(Product, product_id)


def create_product(session: Session, payload: ProductCreate) -> Product:
    product = Product.model_validate(payload)
    session.add(product)
    session.commit()
    session.refresh(product)
    return product


def update_product(
    session: Session, product: Product, payload: ProductUpdate
) -> Product:
    product.sqlmodel_update(payload.model_dump(exclude_unset=True))
    session.add(product)
    session.commit()
    session.refresh(product)
    return product


def delete_product(session: Session, product: Product) -> None:
    session.delete(product)
    session.commit()


def list_orders(
    session: Session,
    *,
    customer_id: int | None = None,
    order_status: OrderStatus | None = None,
    city: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Order]:
    statement = select(Order).options(selectinload(Order.customer))  # type: ignore[arg-type]

    if customer_id is not None:
        statement = statement.where(Order.customer_id == customer_id)
    if order_status is not None:
        statement = statement.where(Order.status == order_status)
    if city is not None:
        statement = statement.join(Customer).join(City).where(City.name == city)

    statement = (
        statement.order_by(col(Order.order_id).desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.exec(statement).all())


def get_order(session: Session, order_id: int) -> Order | None:
    statement = (
        select(Order)
        .options(
            selectinload(Order.customer),  # type: ignore[arg-type]
            selectinload(Order.items).selectinload(OrderItem.product),  # type: ignore[arg-type]
        )
        .where(Order.order_id == order_id)
    )
    return session.exec(statement).first()


# Which status an order may move to next. Delivered and cancelled are final.
ALLOWED_STATUS_CHANGES: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.pending: {OrderStatus.confirmed, OrderStatus.cancelled},
    OrderStatus.confirmed: {
        OrderStatus.out_for_delivery,
        OrderStatus.cancelled,
    },
    OrderStatus.out_for_delivery: {
        OrderStatus.delivered,
        OrderStatus.cancelled,
    },
    OrderStatus.delivered: set(),
    OrderStatus.cancelled: set(),
}


def _label(order_status: OrderStatus) -> str:
    return order_status.value.replace("_", " ")


def _put_stock_back(order: Order) -> None:
    for item in order.items:
        item.product.stock_quantity += item.quantity


def create_order(session: Session, payload: OrderCreate) -> Order:
    customer = session.get(Customer, payload.customer_id)
    if customer is None:
        raise OrderError("Customer not found.", 404)
    if not customer.is_active:
        raise OrderError("This customer is not active.", 409)

    product_ids = [item.product_id for item in payload.items]
    if len(set(product_ids)) != len(product_ids):
        raise OrderError("Each product can only be listed once.", 400)

    # Lock the product rows so two orders can't sell the same last items
    statement = (
        select(Product)
        .where(col(Product.product_id).in_(product_ids))
        .with_for_update()
    )
    products = {p.product_id: p for p in session.exec(statement).all()}

    for item in payload.items:
        product = products.get(item.product_id)
        if product is None:
            raise OrderError(f"Product {item.product_id} not found.", 404)
        if product.is_discontinued:
            raise OrderError(f"{product.name} is no longer sold.", 409)
        if product.stock_quantity < item.quantity:
            raise OrderError(
                f"Only {product.stock_quantity} of {product.name} left.", 409
            )

    code = (payload.discount_code or "").strip() or None
    if code is not None:
        discount = session.get(DiscountCode, code)
        if discount is None:
            raise OrderError("Discount code not found.", 404)
        if not discount.valid_from <= date.today() <= discount.valid_to:
            raise OrderError("This discount code is not valid today.", 409)

    order = Order(
        customer_id=payload.customer_id,
        delivery_fee=payload.delivery_fee,
        discount_code=code,
    )
    for item in payload.items:
        product = products[item.product_id]
        product.stock_quantity -= item.quantity
        # The price is copied now, so later price changes don't touch the order
        order.items.append(
            OrderItem(
                product_id=item.product_id,
                quantity=item.quantity,
                unit_price=product.unit_price,
            )
        )

    session.add(order)
    session.commit()
    created = get_order(session, order.order_id)  # type: ignore[arg-type]
    assert created is not None
    return created


def update_order(session: Session, order: Order, payload: OrderUpdate) -> Order:
    current = OrderStatus(order.status)
    if not ALLOWED_STATUS_CHANGES[current]:
        raise OrderError(f"A {_label(current)} order can't be changed.", 409)

    changes = payload.model_dump(exclude_unset=True)

    if "rider_id" in changes:
        rider_id = changes["rider_id"]
        if rider_id is not None and session.get(Rider, rider_id) is None:
            raise OrderError("Rider not found.", 404)

    new_status = changes.get("status")
    if new_status is not None and new_status != current:
        new_status = OrderStatus(new_status)
        if new_status not in ALLOWED_STATUS_CHANGES[current]:
            raise OrderError(
                f"An order that is {_label(current)} can't be changed to "
                f"{_label(new_status)}.",
                409,
            )
        if new_status == OrderStatus.cancelled:
            _put_stock_back(order)
        if new_status == OrderStatus.delivered:
            order.delivered_at = utc_now()
        order.status = new_status.value  # type: ignore[assignment]

    if "rider_id" in changes:
        order.rider_id = changes["rider_id"]
    if changes.get("delivery_fee") is not None:
        order.delivery_fee = changes["delivery_fee"]

    session.add(order)
    session.commit()
    updated = get_order(session, order.order_id)  # type: ignore[arg-type]
    assert updated is not None
    return updated


def delete_order(session: Session, order: Order) -> None:
    current = OrderStatus(order.status)
    if current not in (OrderStatus.pending, OrderStatus.cancelled):
        raise OrderError(
            "Only pending or cancelled orders can be deleted. "
            "Cancel the order first.",
            409,
        )
    if current == OrderStatus.pending:
        _put_stock_back(order)
    for item in order.items:
        session.delete(item)
    session.delete(order)
    session.commit()


def list_customers(
    session: Session,
    *,
    is_active: bool | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Customer]:
    statement = select(Customer)
    if is_active is not None:
        statement = statement.where(Customer.is_active == is_active)
    statement = (
        statement.order_by(col(Customer.full_name), col(Customer.customer_id))
        .offset(offset)
        .limit(limit)
    )
    return list(session.exec(statement).all())


def list_suppliers(
    session: Session, *, limit: int = 20, offset: int = 0
) -> list[Supplier]:
    statement = (
        select(Supplier)
        .order_by(col(Supplier.name))
        .offset(offset)
        .limit(limit)
    )
    return list(session.exec(statement).all())
