from crm.ai import summarize_customers
from crm.store import fetch_customers, insert_customer


def cmd_list(args):
    for customer in fetch_customers():
        print(customer.name, customer.email)


def cmd_add(args):
    customer = insert_customer(args.name, args.email)
    print("Created", customer.name)


def cmd_summarize(args):
    print(summarize_customers(fetch_customers()))
