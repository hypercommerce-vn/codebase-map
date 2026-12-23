from anthropic import Anthropic


def format_line(customer):
    return f"- {customer.name} <{customer.email}>"


def summarize_customers(customers):
    client = Anthropic()
    listing = "\n".join(map(format_line, customers))
    message = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=300,
        messages=[{"role": "user", "content": f"Summarize:\n{listing}"}],
    )
    return message.content[0].text
