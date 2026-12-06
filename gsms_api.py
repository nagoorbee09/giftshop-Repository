"""
REST-style JSON endpoints for the Gift Shop Management System (GSMS).

Place this file at: gsms/api.py
Then add: path("api/", include("gsms.api")),
to gsms_project/urls.py (see API_SETUP.md).
All endpoints require an authenticated Django user.
"""

import json
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.http import require_GET, require_POST

from .models import Product, Customer, Sale, PaymentMethod
from .services import SalesService


def _json_error(message, status=400):
    return JsonResponse({"success": False, "error": str(message)}, status=status)


def _read_json(request):
    if request.content_type != "application/json":
        raise ValueError("Content-Type must be application/json.")
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Request body must contain valid JSON.")


@login_required
@require_GET
def products_api(request):
    """GET /api/products/ - return active gift shop products."""
    products = Product.objects.filter(active=True).select_related(
        "category", "supplier"
    ).order_by("name")

    results = [
        {
            "product_id": p.product_id,
            "code": p.code,
            "name": p.name,
            "category": p.category.name,
            "supplier": p.supplier.name if p.supplier else None,
            "selling_price": str(p.selling_price),
            "stock_qty": p.stock_qty,
            "reorder_level": p.reorder_level,
            "is_low_stock": p.is_low_stock,
            "is_out_of_stock": p.is_out_of_stock,
        }
        for p in products
    ]
    return JsonResponse({"success": True, "count": len(results), "products": results})


@login_required
@require_GET
def customers_api(request):
    """GET /api/customers/ - return the customer list."""
    customers = Customer.objects.all().order_by("name")
    results = [
        {
            "customer_id": c.customer_id,
            "name": c.name,
            "phone": c.phone,
            "email": c.email,
        }
        for c in customers
    ]
    return JsonResponse({"success": True, "count": len(results), "customers": results})


@login_required
@require_POST
def create_customer_api(request):
    """POST /api/customers/create/ - create a customer from JSON."""
    try:
        data = _read_json(request)
        name = str(data.get("name", "")).strip()
        phone = str(data.get("phone", "")).strip()
        email = str(data.get("email", "")).strip()

        if not name or not phone:
            return _json_error("Both name and phone are required.")

        customer = Customer.objects.create(
            name=name,
            phone=phone,
            email=email or None,
        )
        return JsonResponse(
            {
                "success": True,
                "message": "Customer created successfully.",
                "customer": {
                    "customer_id": customer.customer_id,
                    "name": customer.name,
                    "phone": customer.phone,
                    "email": customer.email,
                },
            },
            status=201,
        )
    except ValueError as exc:
        return _json_error(exc)
    except Exception:
        return _json_error("Unable to create customer.", status=500)


@login_required
@require_GET
def inventory_api(request):
    """GET /api/inventory/ - return stock quantities and low-stock products."""
    products = Product.objects.filter(active=True).select_related("category").order_by("name")
    results = [
        {
            "product_id": p.product_id,
            "code": p.code,
            "name": p.name,
            "category": p.category.name,
            "stock_qty": p.stock_qty,
            "reorder_level": p.reorder_level,
            "is_low_stock": p.is_low_stock,
        }
        for p in products
    ]
    low_stock_count = sum(1 for item in results if item["is_low_stock"])
    return JsonResponse(
        {
            "success": True,
            "total_products": len(results),
            "low_stock_products": low_stock_count,
            "inventory": results,
        }
    )


@login_required
@require_GET
def sales_api(request):
    """GET /api/sales/ - return recent sales records."""
    sales = Sale.objects.select_related("customer", "user").order_by("-sale_date")[:100]
    results = [
        {
            "sale_id": sale.sale_id,
            "transaction_no": sale.transaction_no,
            "sale_date": sale.sale_date.isoformat(),
            "customer": sale.customer.name if sale.customer else None,
            "cashier": sale.user.username,
            "subtotal": str(sale.subtotal),
            "discount": str(sale.discount),
            "total": str(sale.total),
            "status": sale.status,
        }
        for sale in sales
    ]
    return JsonResponse({"success": True, "count": len(results), "sales": results})


@login_required
@require_POST
def checkout_api(request):
    """
    POST /api/checkout/ - create a sale and deduct stock through SalesService.

    JSON example:
    {
      "items": [{"product_id": 1, "quantity": 2}],
      "customer_id": 1,
      "discount": "5.00",
      "payment_method": "cash"
    }
    """
    try:
        data = _read_json(request)
        items = data.get("items", [])
        if not isinstance(items, list) or not items:
            return _json_error("'items' must be a non-empty list.")

        discount = Decimal(str(data.get("discount", "0.00")))
        payment_method = data.get("payment_method", PaymentMethod.CASH)

        if payment_method not in PaymentMethod.values:
            return _json_error("Invalid payment_method.")

        sale = SalesService.process_checkout(
            user=request.user,
            items_data=items,
            customer_id=data.get("customer_id") or None,
            discount=discount,
            payment_method=payment_method,
        )

        return JsonResponse(
            {
                "success": True,
                "message": "Sale completed successfully.",
                "sale_id": sale.sale_id,
                "transaction_no": sale.transaction_no,
                "subtotal": str(sale.subtotal),
                "discount": str(sale.discount),
                "total": str(sale.total),
                "receipt_url": f"/pos/receipt/{sale.sale_id}/",
            },
            status=201,
        )
    except (ValueError, InvalidOperation) as exc:
        return _json_error(exc)
    except ValidationError as exc:
        message = exc.messages[0] if hasattr(exc, "messages") else str(exc)
        return _json_error(message)
    except Exception:
        return _json_error("Checkout could not be completed.", status=500)


urlpatterns = [
    path("products/", products_api, name="api_products"),
    path("customers/", customers_api, name="api_customers"),
    path("customers/create/", create_customer_api, name="api_create_customer"),
    path("inventory/", inventory_api, name="api_inventory"),
    path("sales/", sales_api, name="api_sales"),
    path("checkout/", checkout_api, name="api_checkout"),
]
