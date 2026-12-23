import argparse

from crm.commands import cmd_add, cmd_list, cmd_summarize


def build_parser():
    parser = argparse.ArgumentParser(prog="crm")
    sub = parser.add_subparsers(required=True)

    list_parser = sub.add_parser("list", help="List customers")
    list_parser.set_defaults(func=cmd_list)

    add_parser = sub.add_parser("add", help="Create a customer")
    add_parser.add_argument("name")
    add_parser.add_argument("email")
    add_parser.set_defaults(func=cmd_add)

    summary_parser = sub.add_parser("summarize", help="Summarize customers with AI")
    summary_parser.set_defaults(func=cmd_summarize)
    return parser


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
