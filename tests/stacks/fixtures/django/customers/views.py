from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .services import create_customer, list_customers


@login_required
def customer_list(request):
    return render(request, "customers/list.html", {"customers": list_customers()})


@require_POST
def customer_create(request):
    create_customer(request.POST["name"], request.POST["email"])
    return redirect("customer_list")


def login_view(request):
    user = authenticate(
        request, username=request.POST.get("u"), password=request.POST.get("p")
    )
    if user:
        login(request, user)
    return render(request, "login.html")
