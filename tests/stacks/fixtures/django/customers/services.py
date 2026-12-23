from customers.models import Customer


def list_customers():
    return Customer.objects.all()


def create_customer(name, email):
    return Customer.objects.create(name=name, email=email)
